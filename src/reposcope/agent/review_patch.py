"""Quote-bound review patches. Literal integrity is not semantic verification."""

from copy import deepcopy
from typing import Literal

from pydantic import Field

from reposcope.agent.contracts import AgentAnswer, StrictModel
from reposcope.agent.verifier import validate_answer, validate_evidence
from reposcope.config import RepoScopeError
from reposcope.models import digest


class ReviewFact(StrictModel):
    side: Literal["base", "head"]
    evidence_id: str = Field(min_length=1, max_length=200)
    quote: str = Field(min_length=3, max_length=240)


class ReviewCheck(StrictModel):
    # null identifies the summary; every existing claim ID is a separate target.
    claim_id: str | None = Field(default=None, max_length=100)
    facts: list[ReviewFact] = Field(default_factory=list, max_length=4)
    decision: Literal["keep", "replace", "unreviewed"]
    replacement: str | None = Field(default=None, max_length=3000)


class ReviewPatch(StrictModel):
    checks: list[ReviewCheck] = Field(min_length=1, max_length=9)


def review_requirements(store, report, draft):
    """Version requirements from the original answer, before unread IDs are hidden."""
    by_target = {
        c["claim_id"]: set(c.get("evidence_ids", [])) | set(c.get("counterevidence_ids", [])) for c in draft["claims"]
    }
    all_ids = set().union(*by_target.values()) if by_target else set()
    evidence = {eid: validate_evidence(store, report, eid) for eid in sorted(all_ids)}
    return [
        {
            "claim_id": cid,
            "evidence_ids": sorted(ids),
            "required_sides": [
                side
                for side in ("base", "head")
                if any(evidence[eid]["snapshot_id"] == report[side]["snapshot_id"] for eid in ids)
            ],
            "keep_requires_facts": cid is None or bool(ids),
        }
        for cid, ids in [(None, all_ids), *by_target.items()]
    ]


def review_readiness(requirements, supplied):
    """Structural eligibility only; never a claim-support verdict."""
    allowed = set(supplied)
    rows = [
        {
            "claim_id": r["claim_id"],
            "missing_sources": len(set(r["evidence_ids"]) - allowed),
            "required_sides": r["required_sides"],
            "keep_requires_facts": r["keep_requires_facts"],
        }
        for r in requirements
    ]
    unavailable = [bool(r["missing_sources"]) or (r["claim_id"] is None and not allowed) for r in rows]
    for row, blocked in zip(rows, unavailable, strict=True):
        row["allowed_decisions"] = (
            ["unreviewed"]
            if blocked
            else ["keep", "unreviewed"]
            if any(unavailable)
            else ["keep", "replace", "unreviewed"]
        )
    return rows


def apply_review_patch(store, report, draft, payload, packing):
    patch = ReviewPatch.model_validate(payload)
    original = {c["claim_id"]: c for c in draft["claims"]}
    targets = [c.claim_id for c in patch.checks]
    if len(set(targets)) != len(targets) or set(targets) != {None, *original}:
        raise RepoScopeError(
            "review_target_mismatch", "Review must cover summary and every original claim exactly once"
        )
    allowed = set(packing["supplied_evidence_ids"])
    requirements = review_requirements(store, report, draft)
    readiness = {r["claim_id"]: r for r in review_readiness(requirements, allowed)}
    requirements_by_target = {r["claim_id"]: r for r in requirements}
    answer = deepcopy({key: draft[key] for key in AgentAnswer.model_fields if key in draft})
    revised = {c["claim_id"]: c for c in answer["claims"]}
    audits = []
    for check in patch.checks:
        available = readiness[check.claim_id]
        if check.decision not in available["allowed_decisions"]:
            code = (
                "review_incomplete_target"
                if available["allowed_decisions"] == ["unreviewed"]
                else "review_incomplete_patch"
            )
            raise RepoScopeError(code, "Decision is unavailable under the original target's source coverage")
        if check.decision == "unreviewed":
            if check.facts or check.replacement is not None:
                raise RepoScopeError(
                    "review_invalid_patch", "An unreviewed target cannot introduce facts or replacements"
                )
            audits.append({"claim_id": check.claim_id, "decision": "unreviewed", "facts": []})
            continue
        ids = set(requirements_by_target[check.claim_id]["evidence_ids"])
        if not check.facts:
            if check.claim_id is not None and not ids and check.decision == "keep" and check.replacement is None:
                audits.append(
                    {
                        "claim_id": check.claim_id,
                        "decision": "keep",
                        "facts": [],
                        "source_review": "not_applicable; original text retained",
                    }
                )
                continue
            raise RepoScopeError("review_missing_facts", "A source-checked target requires literal source facts")
        facts = []
        for fact in check.facts:
            if fact.evidence_id not in allowed:
                raise RepoScopeError("review_unseen_evidence", "Review quote body was not supplied")
            value = validate_evidence(store, report, fact.evidence_id)
            if value["snapshot_id"] != report[fact.side]["snapshot_id"]:
                raise RepoScopeError("review_wrong_side", "Quote does not belong to the declared version")
            lines = value["source"].split("\n")
            count = len(fact.quote.strip().split("\n"))
            offsets = [
                i
                for i in range(len(lines) - count + 1)
                if fact.quote.strip() and "\n".join(lines[i : i + count]).strip() == fact.quote.strip()
            ]
            if not offsets:
                raise RepoScopeError(
                    "review_invalid_quote", "Quote must cover complete source lines, not a matching prefix"
                )
            facts.append(
                {
                    "side": fact.side,
                    "evidence_id": fact.evidence_id,
                    "quote_hash": digest(fact.quote),
                    "start": value["start"] + offsets[0],
                    "end": value["start"] + offsets[0] + count - 1,
                }
            )
        if ids - allowed:
            raise RepoScopeError(
                "review_incomplete_target", "Target has original source bodies missing from this request"
            )
        required_sides = set(requirements_by_target[check.claim_id]["required_sides"])
        if not required_sides <= {fact.side for fact in check.facts}:
            raise RepoScopeError("review_version_loss", "Review cannot drop an original supporting version")
        if check.decision == "keep":
            if check.replacement is not None:
                raise RepoScopeError("review_invalid_patch", "Keep must preserve original text and references")
        else:
            if not check.replacement or not check.replacement.strip():
                raise RepoScopeError("review_invalid_patch", "Replacement text is required")
            if check.claim_id is None:
                answer["summary"] = check.replacement
            else:
                claim = revised[check.claim_id]
                claim["text"] = check.replacement
                # Original support and counterevidence cannot silently disappear.
                claim["evidence_ids"] = list(
                    dict.fromkeys(claim["evidence_ids"] + [f.evidence_id for f in check.facts])
                )
        audits.append({"claim_id": check.claim_id, "decision": check.decision, "facts": facts})
    changed = any(c.decision == "replace" for c in patch.checks)
    if changed and any(c.decision == "unreviewed" for c in patch.checks):
        raise RepoScopeError(
            "review_incomplete_patch", "Do not publish a partially checked rewrite of an interdependent answer"
        )
    # Claims, execution references, caveats, unknowns, and next steps remain intact.
    # This deliberately does not claim that a literal quote entails the revised text.
    return validate_answer(store, report, answer), audits
