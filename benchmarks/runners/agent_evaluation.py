"""Agent engineering metrics and independently reviewed semantic evaluation.

Missing/failed runs stay in denominators. This module never generates reference labels.
"""

import argparse
import json
import math
from pathlib import Path
from statistics import mean

from benchmarks.runners.metrics import paired_group_interval
from reposcope.models import digest


def quantile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    low, high = math.floor(position), math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def validate_dataset(tasks, annotations, *, formal):
    by_id, groups = {}, {}
    for task in tasks:
        if task["task_id"] in by_id:
            raise ValueError("Duplicate task ID")
        group, split = task["origin_group"], task["split"]
        if group in groups and groups[group] != split:
            raise ValueError("Same-origin tasks cross dataset splits")
        groups[group] = split
        by_id[task["task_id"]] = task
    reviews = {}
    for annotation in annotations:
        task_id = annotation["task_id"]
        if task_id not in by_id or task_id in reviews:
            raise ValueError("Unknown or repeated annotation task ID")
        if (
            annotation["origin_group"] != by_id[task_id]["origin_group"]
            or annotation["split"] != by_id[task_id]["split"]
        ):
            raise ValueError("Annotation task binding mismatch")
        if formal:
            if (
                annotation.get("annotation_status") != "reviewed"
                or annotation.get("reviewer_kind") != "human"
                or not annotation.get("reviewer_id")
                or not annotation.get("reviewed_at")
                or not annotation.get("reference_answer")
                or annotation.get("group_review_status") != "confirmed"
            ):
                raise ValueError("Formal scoring requires independent human semantic and origin-group review")
            if not isinstance(annotation.get("requires_validation"), bool):
                raise ValueError("Reviewed tasks must explicitly state whether validation is required")
        reviews[task_id] = annotation
    if formal and set(reviews) != set(by_id):
        raise ValueError("Formal scoring requires a reviewed annotation for every task")
    return by_id, reviews


def evidence_recall_at_k(required, ranked, k):
    """Exact reviewed evidence IDs in one explicit task ranking; not span/semantic equivalence."""
    if not required:
        return None
    if k < 1 or not all(isinstance(value, str) for value in required + ranked):
        raise ValueError("Evidence ranking requires string identifiers and positive k")
    ranking = list(dict.fromkeys(ranked))[:k]
    return len(set(required).intersection(ranking)) / len(set(required))


def evaluate(tasks, predictions, annotations=(), *, formal=False):
    task_map, reviews = validate_dataset(tasks, annotations, formal=formal)
    prediction_map = {}
    for prediction in predictions:
        task_id = prediction["task_id"]
        if task_id not in task_map or task_id in prediction_map:
            raise ValueError("Predictions require exactly one result per task for a single arm/repeat")
        task = task_map[task_id]
        for field in ("base_sha", "head_sha"):
            if task.get(field) and prediction.get(field) != task[field]:
                raise ValueError("Prediction snapshot mismatch")
        prediction_map[task_id] = prediction
    rows = []
    for task_id, task in task_map.items():
        prediction = prediction_map.get(task_id, {})
        report = prediction.get("report") or {}
        agent = report.get("metadata", {}).get("agent", {})
        answer = report.get("agent_answer") or {}
        tools = report.get("tool_calls", [])
        typed = all(isinstance(tool.get("result"), dict) and "status" in tool["result"] for tool in tools)
        valid = [
            tool
            for tool in tools
            if isinstance(tool.get("result"), dict) and tool["result"].get("status") in {"ok", "cached"}
        ]
        cached = [
            tool for tool in tools if isinstance(tool.get("result"), dict) and tool["result"].get("status") == "cached"
        ]
        comparisons = [row for row in report.get("executions", []) if row.get("kind") == "comparison"]
        comparable = any(
            row.get("comparison", {}).get("comparable") and row.get("comparison", {}).get("tests")
            for row in comparisons
        )
        review = prediction.get("answer_review")
        semantic = None
        if formal:
            if prediction and (
                not review
                or review.get("reviewer_kind") != "human"
                or not review.get("reviewer_id")
                or not review.get("reviewed_at")
                or review.get("prediction_hash") != digest(report)
            ):
                raise ValueError("Each submitted answer needs a human review bound to its report hash")
            semantic = bool(
                prediction
                and review.get("answers_question")
                and review.get("evidence_supports_answer")
                and not review.get("critical_errors")
                and (not reviews[task_id].get("requires_validation") or comparable)
            )
            if review:
                for metric in ("evidence_support_rate", "unsupported_claim_rate", "correct_unknown_rate"):
                    value = review.get(metric)
                    if value is not None and (
                        not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 <= value <= 1
                    ):
                        raise ValueError("Reviewed quality rates must be numeric values between zero and one")
        usage = agent.get("usage", {})
        required = reviews.get(task_id, {}).get("required_evidence", [])
        ranking = prediction.get("retrieved_evidence_ids")
        recovery = prediction.get("recovery_success")
        if recovery is not None and not isinstance(recovery, bool):
            raise ValueError("Recovery outcome must be a verified boolean or unavailable")
        rows.append(
            {
                "case_id": task_id,
                "origin_group": task["origin_group"],
                "status": prediction.get("status", "missing"),
                "has_reference_validated_answer": answer.get("reference_validation") == "passed",
                "model_finished": agent.get("completion_reason") == "model_finished",
                "comparable_validation": bool(comparable),
                "business_success": semantic,
                "evidence_support_rate": review.get("evidence_support_rate") if formal and review else None,
                "unsupported_claim_rate": review.get("unsupported_claim_rate") if formal and review else None,
                "correct_unknown_rate": review.get("correct_unknown_rate") if formal and review else None,
                "tool_valid_rate": len(valid) / len(tools) if tools and typed else None,
                "repeated_tool_rate": len(cached) / len(tools) if tools and typed else None,
                "evidence_recall_at_5": evidence_recall_at_k(required, ranking, 5)
                if formal and ranking is not None
                else None,
                "evidence_recall_at_10": evidence_recall_at_k(required, ranking, 10)
                if formal and ranking is not None
                else None,
                "recovery_success": recovery,
                "seconds": prediction.get("seconds"),
                "tokens": usage.get("charged_tokens", usage.get("input_tokens", 0) + usage.get("output_tokens", 0)),
                "estimated_cost": prediction.get("estimated_cost"),
                "cost_currency": prediction.get("cost_currency"),
                "failure_reason": agent.get("completion_reason")
                if agent.get("completion_reason") != "model_finished"
                else None,
            }
        )
    latencies = [row["seconds"] for row in rows if row["seconds"] is not None]
    costs = [row["estimated_cost"] for row in rows if row["estimated_cost"] is not None]
    successes = sum(row["business_success"] is True for row in rows)
    currencies = {row["cost_currency"] for row in rows if row["estimated_cost"] is not None}
    if costs and (None in currencies or len(currencies) != 1):
        raise ValueError("Do not aggregate costs with missing or mixed currencies")
    metrics = {}
    for field in (
        "evidence_support_rate",
        "unsupported_claim_rate",
        "correct_unknown_rate",
        "tool_valid_rate",
        "repeated_tool_rate",
        "evidence_recall_at_5",
        "evidence_recall_at_10",
        "recovery_success",
    ):
        values = [row[field] for row in rows if row[field] is not None]
        metrics[field] = {"value": mean(values) if values else None, "denominator": len(values)}
    return {
        "scope": "formal-independent-human-review" if formal else "engineering-only-unreviewed",
        "task_count": len(rows),
        "missing_or_failed": sum(row["status"] != "completed" for row in rows),
        "business_success_rate": successes / len(rows) if formal and rows else None,
        "reference_validated_answer_rate": mean(row["has_reference_validated_answer"] for row in rows)
        if rows
        else None,
        "latency_p50": quantile(latencies, 0.5),
        "latency_p95": quantile(latencies, 0.95),
        "latency_denominator": len(latencies),
        "cost_denominator": len(costs),
        "cost_per_success": sum(costs) / successes if formal and successes and len(costs) == len(rows) else None,
        "quality_warning": "Reference validity and model_finished do not imply semantic/business success",
        "metric_definitions": {
            "evidence_recall": "Exact evidence IDs in an explicitly supplied task ranking; unavailable without reviewed labels/ranking",
            "tool_rates": "Typed recorded actions only; legacy/unrecorded rejected proposals are not silently treated as valid",
            "recovery": "Only supplied verified recovery outcomes; ordinary runs are excluded",
        },
        "metrics": metrics,
        "cases": rows,
    }


def compare(left, right, metric="business_success"):
    if left["scope"] != right["scope"]:
        raise ValueError("Cannot compare formal and engineering-only scopes")
    return paired_group_interval(left, right, metric)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("tasks", type=Path)
    parser.add_argument("predictions", type=Path)
    parser.add_argument("--annotations", type=Path)
    parser.add_argument("--formal", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = evaluate(
        json.loads(args.tasks.read_text()),
        json.loads(args.predictions.read_text()),
        json.loads(args.annotations.read_text()) if args.annotations else [],
        formal=args.formal,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
