"""Package explicit AI semantic judgments without creating or modifying human gold.

This runner checks bindings and aggregates supplied judgments; it does not infer
semantic labels from model_finished, citations, or the model's self-assessment.
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from reposcope.models import digest

VERDICTS = {"supported", "partial", "incorrect", "no_answer"}
STOP_PLACEHOLDER = "Investigation stopped before a supported final answer was produced."


def build_review(tasks, predictions, references, notes, *, dataset_path):
    task_map = {row["task_id"]: row for row in tasks}
    reference_map = {row["task_id"]: row for row in references}
    if len(task_map) != len(tasks) or len(reference_map) != len(references):
        raise ValueError("Duplicate task/reference identity")
    if set(task_map) != set(reference_map):
        raise ValueError("Every task needs a source review")
    if any(row.get("reviewer_kind") != "ai" or row.get("formal_scoring_allowed") is not False for row in references):
        raise ValueError("This package must remain explicitly AI-reviewed, never human gold")
    seen, rows = set(), []
    for prediction in predictions:
        task_id = prediction["task_id"]
        if task_id in seen or task_id not in task_map:
            raise ValueError("Duplicate or unknown prediction")
        seen.add(task_id)
        task, reference = task_map[task_id], reference_map[task_id]
        for field in ("base_sha", "head_sha"):
            if prediction[field] != task[field] or reference[field] != task[field]:
                raise ValueError("Review snapshot mismatch")
        report = prediction["report"]
        if prediction["report_hash"] != digest(report):
            raise ValueError("Prediction report hash mismatch")
        answer = report.get("agent_answer") or {}
        reason = report.get("metadata", {}).get("agent", {}).get("completion_reason")
        substantive = bool(
            answer.get("claims")
            or answer.get("execution_refs")
            or answer.get("summary", "") not in {"", STOP_PLACEHOLDER}
        )
        if task_id in notes:
            note = notes[task_id]
        elif not substantive:
            note = {
                "verdict": "no_answer",
                "findings": [f"保留了确定性报告，但 Agent 仅输出停止占位回答（{reason}），未提交任务语义结论。"],
            }
        else:
            raise ValueError("Substantive answers require an explicit semantic judgment")
        if set(note) - {"verdict", "findings", "critical_errors", "claim_verdicts"}:
            raise ValueError("Judgment notes cannot override review provenance or bindings")
        if note["verdict"] not in VERDICTS or not note.get("findings"):
            raise ValueError("Review requires a known verdict and concrete findings")
        if note["verdict"] == "no_answer" and substantive:
            raise ValueError("Cannot discard a substantive answer as absent")
        claim_verdicts = note.get("claim_verdicts")
        if claim_verdicts is not None and set(claim_verdicts) != {c["claim_id"] for c in answer.get("claims", [])}:
            raise ValueError("Claim-level judgments must cover the exact answer claims")
        rows.append(
            {
                "task_id": task_id,
                "run_id": prediction["run_id"],
                "prediction_hash": prediction["report_hash"],
                "reference_review_hash": digest(reference),
                "reviewer_kind": "ai",
                "reviewer_id": "codex-source-audit",
                "annotation_status": "ai_reviewed",
                "formal_scoring_allowed": False,
                "completion_reason": reason,
                "reference_validation": answer.get("reference_validation"),
                "reference_answer": reference["reference_answer"],
                "requires_validation": reference["requires_validation"],
                "critical_errors": note.get("critical_errors", []),
                **note,
            }
        )
    if seen != set(task_map) or set(notes) - seen:
        raise ValueError("Every task must have one prediction; notes cannot refer to other tasks")
    counts = dict(Counter(row["verdict"] for row in rows))
    return {
        "schema_version": 1,
        "scope": "ai-assisted-development-semantic-review",
        "reviewer_kind": "ai",
        "formal_scoring_allowed": False,
        "dataset_path": str(dataset_path),
        "tasks_hash": digest(tasks),
        "reference_reviews_hash": digest(references),
        "task_count": len(rows),
        "verdict_counts": counts,
        "formal_business_success_rate": None,
        "limitations": [
            "Same coding assistant reviewed source and answers; not an independent or blinded human review.",
            "Reference notes are AI-authored proposals, never formal gold.",
            "Selected development tasks and one prediction per task; no generalization or causal gain claim.",
            "No target tests were executed during this semantic audit.",
            "supported means core static answer is supported under this rubric, not all possible behavior verified.",
        ],
        "cases": rows,
    }


def render_review(review):
    lines = [
        "# 开发预测语义评审（AI 辅助）",
        "",
        "本表由 Codex 对照固定版本源码评审，不是独立人工金标或正式准确率。",
        "supported=核心静态结论有支持；partial=缺少关键调查；incorrect=核心结论错误；no_answer=停止占位。",
        "",
        f"共 {review['task_count']} 条：`{review['verdict_counts']}`。",
        "",
        "| 任务 | 结论 | 发现 |",
        "| --- | --- | --- |",
    ]
    for row in review["cases"]:
        findings = " / ".join(row["findings"]).replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {row['task_id']} | {row['verdict']} | {findings} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset", type=Path)
    parser.add_argument("references", type=Path)
    parser.add_argument("notes", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    dataset = json.loads(args.dataset.read_text())
    review = build_review(
        dataset["tasks"],
        dataset["predictions"],
        json.loads(args.references.read_text()),
        json.loads(args.notes.read_text()),
        dataset_path=args.dataset,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(review, ensure_ascii=False, indent=2) + "\n")
    args.output.with_suffix(".md").write_text(render_review(review))
    print(json.dumps({"task_count": review["task_count"], "verdict_counts": review["verdict_counts"]}))
