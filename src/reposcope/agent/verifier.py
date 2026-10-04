"""Deterministic reference checks, deliberately distinct from semantic review."""

from reposcope.agent.contracts import AgentAnswer, InvestigationPlan
from reposcope.agent.relation_references import query_observation, relation_observation
from reposcope.config import RepoScopeError
from reposcope.models import digest


def validate_evidence(store, report, evidence_id):
    value = store.get("evidence", evidence_id)
    allowed = {report[side]["snapshot_id"] for side in ("base", "head")}
    if value["snapshot_id"] not in allowed:
        raise RepoScopeError("invalid_evidence", "Evidence belongs to another snapshot")
    snapshot = store.snapshot(value["snapshot_id"])
    lines = snapshot.files.get(value["path"], "").splitlines()
    if value["path"] not in snapshot.files or not 1 <= value["start"] <= value["end"] <= max(1, len(lines)):
        raise RepoScopeError("invalid_evidence", "Evidence source range is invalid")
    source = "\n".join(lines[value["start"] - 1 : value["end"]])
    if source != value["source"] or digest(source) != value["content_hash"]:
        raise RepoScopeError("invalid_evidence", "Evidence content hash does not match source")
    if digest(value) != evidence_id:
        raise RepoScopeError("invalid_evidence", "Evidence identity does not match content")
    return value


def validate_plan(store, report, plan):
    plan = InvestigationPlan.model_validate(plan)
    ids = [hypothesis.hypothesis_id for hypothesis in plan.hypotheses]
    if len(ids) != len(set(ids)):
        raise RepoScopeError("invalid_plan", "Hypothesis identifiers must be unique")
    for hypothesis in plan.hypotheses:
        for eid in hypothesis.evidence_ids + hypothesis.counterevidence_ids:
            validate_evidence(store, report, eid)
        known_executions = {(row.get("execution_id"), row.get("kind")) for row in report.get("executions", [])}
        if any((ref.execution_id, ref.kind) not in known_executions for ref in hypothesis.execution_refs):
            raise RepoScopeError("invalid_execution", "Plan refers to an execution outside this report")
        if hypothesis.status == "supported" and not (hypothesis.evidence_ids or hypothesis.execution_refs):
            raise RepoScopeError("invalid_plan", "Supported hypothesis requires evidence")
        if hypothesis.status == "contradicted" and not (hypothesis.counterevidence_ids or hypothesis.execution_refs):
            raise RepoScopeError("invalid_plan", "Contradicted hypothesis requires counterevidence")
    return plan


def validate_answer(store, report, answer):
    answer = AgentAnswer.model_validate(answer)
    claim_ids = [claim.claim_id for claim in answer.claims]
    if len(claim_ids) != len(set(claim_ids)):
        raise RepoScopeError("invalid_answer", "Claim identifiers must be unique")
    relations = []
    queries = []
    for claim in answer.claims:
        if claim.kind == "query" and not claim.query_refs:
            raise RepoScopeError("invalid_query_reference", "Query claims require an observed query reference")
        for reference in claim.query_refs:
            queries.append({"claim_id": claim.claim_id, **query_observation(store, report, reference)})
        if claim.kind == "relation" and not claim.relation_refs:
            raise RepoScopeError("invalid_relation_reference", "Relation claims require an observed CALLS reference")
        for reference in claim.relation_refs:
            relations.append({"claim_id": claim.claim_id, **relation_observation(store, report, reference)})
        if claim.status != "unknown" and not (
            claim.evidence_ids
            or claim.relation_refs
            or claim.query_refs
            or claim.execution_refs
            or (claim.kind == "behavioral" and answer.execution_refs)
        ):
            raise RepoScopeError(
                "invalid_answer", "An inferred claim requires source evidence_ids or actual execution_refs"
            )
        for eid in claim.evidence_ids + claim.counterevidence_ids:
            validate_evidence(store, report, eid)
    executions = {(row.get("execution_id"), row.get("kind")): row for row in report.get("executions", [])}
    observations = []
    references = answer.execution_refs + [ref for claim in answer.claims for ref in claim.execution_refs]
    seen_refs = set()
    for ref in references:
        identity = (ref.execution_id, ref.kind)
        if identity in seen_refs:
            continue
        seen_refs.add(identity)
        row = executions.get((ref.execution_id, ref.kind))
        if row is None:
            raise RepoScopeError("invalid_execution", "Execution reference does not belong to this report")
        # Status and comparison facts are copied from executor records, never model text.
        observations.append({key: row[key] for key in ("execution_id", "kind", "status", "comparison") if key in row})
    if answer.completeness == "complete" and (answer.unknowns or report.get("limitations")):
        answer.completeness = "partial"
    if not answer.claims and not answer.execution_refs and answer.completeness == "complete":
        raise RepoScopeError("invalid_answer", "A complete answer requires evidence-bearing claims")
    return {
        **answer.model_dump(),
        "execution_observations": observations,
        "relation_observations": relations,
        "relation_validation": "passed_for_declared_references" if relations else "not_requested",
        "query_observations": queries,
        "query_validation": "passed_for_declared_references" if queries else "not_requested",
        "reference_validation": "passed",
        "semantic_validation": "not_independently_reviewed",
        "limitations": list(report.get("limitations", [])),
    }


def counterexample_checks(report, plan):
    """Surface objective gaps without pretending to verify natural-language truth."""
    return {
        "unresolved_hypotheses": [h["hypothesis_id"] for h in plan["hypotheses"] if h["status"] in {"open", "unknown"}],
        "missing_counterevidence": [h["hypothesis_id"] for h in plan["hypotheses"] if not h["counterevidence_ids"]],
        "test_status": report["test_plan"]["status"],
        "limitations": report.get("limitations", []),
        "meaning": "Absence of counterevidence is not proof; environment failures are not behavioral refutations",
    }
