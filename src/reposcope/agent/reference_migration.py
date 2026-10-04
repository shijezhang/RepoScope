"""One model-approved field migration; preserve the rejected answer's text and IDs."""

import json
import re
from copy import deepcopy

from pydantic import Field, ValidationError

from reposcope.agent.contracts import AgentAnswer, QueryReference, StrictModel
from reposcope.agent.references import ReferenceCodec
from reposcope.agent.relation_references import query_observation
from reposcope.agent.verifier import validate_answer
from reposcope.config import RepoScopeError
from reposcope.llm.investigation import conservative_tokens
from reposcope.models import digest


class ReferenceMove(QueryReference):
    claim_id: str
    index: int = Field(ge=0, le=19)


class ReferenceMigration(StrictModel):
    draft_hash: str
    moves: list[ReferenceMove] = Field(min_length=1, max_length=8)


def migration_candidate(store, report, references, draft):
    if (
        not isinstance(draft, dict)
        or not isinstance(draft.get("claims"), list)
        or any(
            not isinstance(claim, dict)
            or not isinstance(claim.get("evidence_ids", []), list)
            or not isinstance(claim.get("query_refs", []), list)
            for claim in draft["claims"]
        )
    ):
        raise RepoScopeError(
            "invalid_reference_migration", "Other draft schema faults require the existing repair path"
        )
    codec = ReferenceCodec(references)
    candidate = deepcopy(draft)
    moves, details = [], []
    for claim in candidate.get("claims", []):
        retained = []
        for index, value in enumerate(claim.get("evidence_ids", [])):
            if isinstance(value, str) and re.fullmatch(r"A[0-9]+", value) and value in references:
                reference = QueryReference(artifact_id=references[value])
                observation = query_observation(store, report, reference)
                move = {"claim_id": claim["claim_id"], "index": index, "artifact_id": references[value]}
                moves.append(move)
                details.append({**move, "text": claim["text"], "query": observation})
                existing = claim.setdefault("query_refs", [])
                if {"artifact_id": value} not in existing:
                    existing.append({"artifact_id": value})
            else:
                retained.append(value)
        claim["evidence_ids"] = retained
    if not 1 <= len(moves) <= 8:
        raise RepoScopeError("invalid_reference_migration", "No bounded query-reference migration available")
    canonical = codec.transform(candidate, decode=True)
    # Every other source, query and relation reference must already be valid.
    validate_answer(store, report, canonical)
    return moves, details, canonical


def prepare_migration(report, state, provider, remaining, journal):
    try:
        draft = json.loads(state["feedback"]["reference_repair_draft_json"])
        moves, details, _ = migration_candidate(journal.store, report, state.get("references", {}), draft)
    except (RepoScopeError, ValidationError, ValueError, KeyError, TypeError):
        return None  # Other faults keep the existing full-answer repair path.
    schema = ReferenceMigration.model_json_schema()
    schema["properties"]["draft_hash"]["const"] = digest(draft)
    schema["properties"]["moves"].update(minItems=len(moves), maxItems=len(moves))
    wire = provider.prepare(
        {"reference_migration": True, "draft_hash": digest(draft), "allowed_moves": details},
        {"finish": schema},
        [],
        min(state["budget"]["output_tokens"], 512),
    )
    bound = getattr(provider, "request_bound", conservative_tokens)(wire)
    if bound > remaining:
        raise RepoScopeError("budget_exceeded", "Reference migration exceeds remaining budget")
    return wire, {
        "request_upper_bound": bound,
        "remaining_tokens": remaining,
        "reference_migration": True,
        "draft_hash": digest(draft),
        "move_count": len(moves),
        "output_tokens": min(state["budget"]["output_tokens"], 512),
    }


def apply_migration(store, report, references, draft, patch):
    patch = ReferenceMigration.model_validate(patch)
    expected, _, candidate = migration_candidate(store, report, references, draft)

    def key(row):
        return row["claim_id"], row["index"], row["artifact_id"]

    supplied = [row.model_dump() for row in patch.moves]
    if patch.draft_hash != digest(draft) or sorted(map(key, supplied)) != sorted(map(key, expected)):
        raise RepoScopeError("invalid_reference_migration", "Patch must move exactly the original invalid references")
    return AgentAnswer.model_validate(candidate).model_dump()
