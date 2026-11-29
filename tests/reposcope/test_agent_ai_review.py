import copy

import pytest

from benchmarks.runners.agent_ai_review import STOP_PLACEHOLDER, build_review
from benchmarks.runners.agent_evaluation import validate_dataset
from reposcope.models import digest


def packet():
    task = {"task_id": "t", "base_sha": "b", "head_sha": "h", "origin_group": "g", "split": "development"}
    report = {"agent_answer": {"summary": STOP_PLACEHOLDER, "claims": []}}
    prediction = {**task, "run_id": "r", "report": report, "report_hash": digest(report)}
    reference = {
        **task,
        "reviewer_kind": "ai",
        "formal_scoring_allowed": False,
        "requires_validation": False,
        "reference_answer": "Source proposal",
        "annotation_status": "ai_reviewed",
    }
    return task, prediction, reference


def test_ai_review_keeps_missing_answer_in_denominator_and_cannot_be_formal_gold():
    task, prediction, reference = packet()
    result = build_review([task], [prediction], [reference], {}, dataset_path="fixture")
    assert result["verdict_counts"] == {"no_answer": 1}
    assert result["formal_business_success_rate"] is None
    with pytest.raises(ValueError, match="independent human"):
        validate_dataset([task], [reference], formal=True)


def test_ai_review_rejects_report_tampering_and_mismatched_source_version():
    task, prediction, reference = packet()
    corrupt = copy.deepcopy(prediction)
    corrupt["report"]["agent_answer"]["summary"] = "Changed after review"
    with pytest.raises(ValueError, match="hash"):
        build_review([task], [corrupt], [reference], {}, dataset_path="fixture")
    reference["head_sha"] = "different"
    with pytest.raises(ValueError, match="snapshot"):
        build_review([task], [prediction], [reference], {}, dataset_path="fixture")


def test_judgment_cannot_override_ai_provenance():
    task, prediction, reference = packet()
    with pytest.raises(ValueError, match="provenance"):
        build_review(
            [task],
            [prediction],
            [reference],
            {"t": {"verdict": "no_answer", "findings": ["Stopped"], "reviewer_kind": "human"}},
            dataset_path="fixture",
        )


def test_summary_without_claims_still_requires_semantic_review():
    task, prediction, reference = packet()
    prediction["report"]["agent_answer"]["summary"] = "This change removes the timeout entirely."
    prediction["report_hash"] = digest(prediction["report"])
    with pytest.raises(ValueError, match="explicit semantic"):
        build_review([task], [prediction], [reference], {}, dataset_path="fixture")


def test_ai_review_never_infers_success_from_model_finished_or_valid_citations():
    task, prediction, reference = packet()
    prediction["report"]["agent_answer"].update(claims=[{"claim_id": "c"}], reference_validation="passed")
    prediction["report"]["metadata"] = {"agent": {"completion_reason": "model_finished"}}
    prediction["report_hash"] = digest(prediction["report"])
    with pytest.raises(ValueError, match="explicit semantic"):
        build_review([task], [prediction], [reference], {}, dataset_path="fixture")
    with pytest.raises(ValueError, match="exact answer claims"):
        build_review(
            [task],
            [prediction],
            [reference],
            {"t": {"verdict": "partial", "findings": ["Missing change"], "claim_verdicts": {}}},
            dataset_path="fixture",
        )
