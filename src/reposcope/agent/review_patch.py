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


class ReviewRangeFact(StrictModel):
    side: Literal["base", "head"]
    evidence_id: str = Field(min_length=1, max_length=200)
    start: int = Field(ge=1, strict=True)
    end: int = Field(ge=1, strict=True)


class ReviewRangeCheck(ReviewCheck):
    facts: list[ReviewRangeFact] = Field(default_factory=list, max_length=4)


class ReviewRangePatch(StrictModel):
    checks: list[ReviewRangeCheck] = Field(min_length=1, max_length=9)


class ReviewCatalogFact(StrictModel):
    fact_id: str = Field(min_length=1, max_length=32)


class ReviewCatalogCheck(ReviewCheck):
    facts: list[ReviewCatalogFact] = Field(default_factory=list, max_length=4)


class ReviewCatalogPatch(StrictModel):
    checks: list[ReviewCatalogCheck] = Field(min_length=1, max_length=9)


def fact_catalog(records, report):
    """Enumerate only bounded, complete, actually supplied source spans."""
    facts, seen = [], set()
    for record in records:
        lines = record["source"].split("\n")
        for view in record["evidence_views"]:
            start = view["start"]
            while start <= view["end"]:
                end, selected = start - 1, []
                for line in range(start, min(view["end"], start + 11) + 1):
                    candidate = selected + [lines[line - record["start"]]]
                    if len("\n".join(candidate).encode("utf-8")) > 2048:
                        break
                    end, selected = line, candidate
                quote = "\n".join(selected)
                for side in ("base", "head"):
                    key = (side, record["path"], start, end, digest(quote))
                    if record["snapshot_id"] == report[side]["snapshot_id"] and quote.strip() and key not in seen:
                        facts.append(
                            {
                                "fact_id": f"F{len(facts) + 1}",
                                "side": side,
                                "evidence_id": view["evidence_id"],
                                "start": start,
                                "end": end,
                            }
                        )
                        seen.add(key)
                start = max(start + 1, end + 1)
    return facts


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


def review_readiness(requirements, supplied, fact_sides=None):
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
    unavailable = [
        bool(r["missing_sources"])
        or (r["claim_id"] is None and not allowed)
        or (
            fact_sides is not None
            and (not set(r["required_sides"]) <= fact_sides or (r["keep_requires_facts"] and not fact_sides))
        )
        for r in rows
    ]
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
    catalog = packing.get("fact_catalog", []) if packing.get("fact_format") == "catalog" else None
    selected_ids = {}
    if catalog is not None:
        selected = ReviewCatalogPatch.model_validate(payload)
        selected_ids = {c.claim_id: [f.fact_id for f in c.facts] for c in selected.checks}
        lookup = {row["fact_id"]: row for row in catalog}
        if len(lookup) != len(catalog):
            raise RepoScopeError("review_invalid_catalog", "Duplicate fact identities")
        payload = selected.model_dump()
        for check in payload["checks"]:
            expanded = []
            for fact in check["facts"]:
                if fact["fact_id"] not in lookup:
                    raise RepoScopeError("review_unknown_fact", "Fact was not offered in this request")
                expanded.append({k: lookup[fact["fact_id"]][k] for k in ("side", "evidence_id", "start", "end")})
            check["facts"] = expanded
    ranges = packing.get("fact_format") in {"line_range", "catalog"}
    patch = (ReviewRangePatch if ranges else ReviewPatch).model_validate(payload)
    original = {c["claim_id"]: c for c in draft["claims"]}
    targets = [c.claim_id for c in patch.checks]
    if len(set(targets)) != len(targets) or set(targets) != {None, *original}:
        raise RepoScopeError(
            "review_target_mismatch", "Review must cover summary and every original claim exactly once"
        )
    allowed = set(packing["supplied_evidence_ids"])
    requirements = review_requirements(store, report, draft)
    readiness = {
        r["claim_id"]: r
        for r in review_readiness(requirements, allowed, {f["side"] for f in catalog} if catalog is not None else None)
    }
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
        for fact_index, fact in enumerate(check.facts):
            if fact.evidence_id not in allowed:
                raise RepoScopeError("review_unseen_evidence", "Review quote body was not supplied")
            value = validate_evidence(store, report, fact.evidence_id)
            if value["snapshot_id"] != report[fact.side]["snapshot_id"]:
                raise RepoScopeError("review_wrong_side", "Quote does not belong to the declared version")
            lines = value["source"].split("\n")
            if ranges:
                if not value["start"] <= fact.start <= fact.end <= value["end"] or fact.end - fact.start >= 12:
                    raise RepoScopeError(
                        "review_invalid_range",
                        "Fact must select at most 12 complete lines inside its supplied evidence view",
                    )
                quote = "\n".join(lines[fact.start - value["start"] : fact.end - value["start"] + 1])
                if not quote.strip() or len(quote.encode("utf-8")) > 2048:
                    raise RepoScopeError(
                        "review_invalid_range", "Selected fact must be nonempty and at most 2048 UTF-8 bytes"
                    )
                facts.append(
                    {
                        "side": fact.side,
                        "evidence_id": fact.evidence_id,
                        "quote_hash": digest(quote),
                        "start": fact.start,
                        "end": fact.end,
                        "fact_format": "catalog" if catalog is not None else "line_range",
                        **({"fact_id": selected_ids[check.claim_id][fact_index]} if catalog is not None else {}),
                    }
                )
                continue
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
