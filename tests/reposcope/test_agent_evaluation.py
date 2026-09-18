import copy

import pytest

from benchmarks.runners.agent_evaluation import compare, evaluate, evidence_recall_at_k, validate_dataset
from reposcope.models import digest


def tasks():
    return [{"task_id": str(i), "origin_group": "origin-" + str(i), "split": "development"} for i in range(3)]


def annotations():
    return [
        {
            **task,
            "annotation_status": "reviewed",
            "reviewer_kind": "human",
            "reviewer_id": "fixture-reviewer",
            "reviewed_at": "2026-09-19T00:00:00Z",
            "reference_answer": "test reference",
            "group_review_status": "confirmed",
            "requires_validation": True,
        }
        for task in tasks()
    ]


def test_unreviewed_or_model_review_cannot_produce_formal_metrics():
    for kind in (None, "model", "codex"):
        reviews = annotations()
        reviews[0]["reviewer_kind"] = kind
        with pytest.raises(ValueError, match="independent human"):
            evaluate(tasks(), [], reviews, formal=True)
    assert evaluate(tasks(), [])["business_success_rate"] is None


def test_same_origin_split_leakage_is_rejected():
    value = tasks()
    value[1].update(origin_group="origin-0", split="holdout")
    with pytest.raises(ValueError, match="cross dataset"):
        validate_dataset(value, [], formal=False)


def test_missing_answers_stay_in_business_denominator():
    report = {
        "metadata": {"agent": {"completion_reason": "model_finished", "usage": {"charged_tokens": 123}}},
        "agent_answer": {"reference_validation": "passed"},
        "executions": [
            {"kind": "comparison", "comparison": {"comparable": True, "tests": [{"finding": "passed_both"}]}}
        ],
    }
    prediction = {
        "task_id": "0",
        "status": "completed",
        "report": report,
        "seconds": 2,
        "answer_review": {
            "reviewer_kind": "human",
            "reviewer_id": "fixture-reviewer",
            "reviewed_at": "fixture-date",
            "prediction_hash": digest(report),
            "answers_question": True,
            "evidence_supports_answer": True,
            "critical_errors": [],
        },
    }
    result = evaluate(tasks(), [prediction], annotations(), formal=True)
    assert result["business_success_rate"] == 1 / 3
    assert result["missing_or_failed"] == 2
    assert result["latency_denominator"] == 1
    assert result["cost_per_success"] is None
    assert result["cases"][1]["business_success"] is False


def test_worker_complete_and_reference_validity_do_not_equal_business_success():
    prediction = {"task_id": "0", "status": "completed", "report": {"agent_answer": {"reference_validation": "passed"}}}
    result = evaluate(tasks(), [prediction])
    assert result["reference_validated_answer_rate"] == 1 / 3
    assert result["business_success_rate"] is None
    with pytest.raises(ValueError, match="bound to its report hash"):
        evaluate(tasks(), [prediction], annotations(), formal=True)


def test_insufficient_origin_groups_do_not_create_confidence_interval():
    result = evaluate(tasks()[:1], [])
    compared = compare(result, copy.deepcopy(result), "has_reference_validated_answer")
    assert compared["interval"] is None


def test_evidence_recall_uses_unique_exact_ids_and_keeps_empty_gold_unavailable():
    assert evidence_recall_at_k(["a", "b"], ["x", "a", "a", "b"], 2) == 0.5
    assert evidence_recall_at_k([], ["x"], 5) is None


def test_missing_validation_contract_and_legacy_tool_rates_are_explicit():
    reviewed = annotations()
    reviewed[0]["requires_validation"] = None
    with pytest.raises(ValueError, match="explicitly state"):
        evaluate(tasks(), [], reviewed, formal=True)
    result = evaluate(tasks(), [{"task_id": "0", "report": {"tool_calls": [{"tool": "search_code", "result": []}]}}])
    assert result["cases"][0]["tool_valid_rate"] is None
    assert result["metrics"]["evidence_recall_at_5"]["value"] is None
