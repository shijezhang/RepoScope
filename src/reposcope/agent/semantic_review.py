"""Optional, budgeted model revision; never a semantic truth or human-gold gate."""

import time
from copy import deepcopy

from pydantic import ValidationError

from reposcope.agent.change_evidence import cached_changes
from reposcope.agent.contracts import AgentAnswer
from reposcope.agent.review_evidence import ReviewSources
from reposcope.agent.review_patch import (
    ReviewCatalogPatch,
    apply_review_patch,
    fact_catalog,
    review_readiness,
    review_requirements,
)
from reposcope.agent.verifier import validate_evidence
from reposcope.config import RepoScopeError
from reposcope.llm.investigation import conservative_tokens
from reposcope.models import digest

REVIEW_VERSION = "source-review-v4.1-fact-catalog"


def source_pairs(journal, report):
    """Prefer existing whole symbol boundaries; retain diff windows as fallback.

    This does not add AST rules, graph edges or interpretations of expressions.
    Side identities and exact hunk ranges remain attached to every alternative.
    """
    snapshots = {side: journal.store.snapshot(report[side]["snapshot_id"]) for side in ("base", "head")}
    for pair, _ in cached_changes(journal, report):
        whole = deepcopy(pair)
        expanded = False
        for side in ("base", "head"):
            window = pair[side]
            candidates = [
                s
                for s in snapshots[side].symbols
                if s.path == window.get("path")
                and s.qualname in pair["owners"]
                and s.kind != "Module"
                and s.start <= window["end"]
                and s.end >= window["start"]
            ]
            if len(candidates) != 1:
                break  # Ambiguous owners must not be silently selected.
            symbol = candidates[0]
            prefix = "old" if side == "base" else "new"
            ranges = pair.get("hunk_ranges", [pair["ranges"]])
            if any(
                h[prefix + "_count"]
                and not symbol.start
                <= h[prefix + "_start"]
                <= h[prefix + "_start"] + h[prefix + "_count"] - 1
                <= symbol.end
                for h in ranges
            ):
                break
            eid = journal.store.evidence(snapshots[side], symbol)
            whole[side] = {"evidence_id": eid, **validate_evidence(journal.store, report, eid)}
            expanded = True
        else:
            if expanded:
                whole["source_scope"] = "Whole existing parser symbol on each side; ranges identify changes only"
                yield whole, pair
                continue
        yield pair, None


def prepare_review(runtime, remaining):
    state, report, provider = runtime.state, runtime.report, runtime.context_provider
    bound = getattr(provider, "request_bound", conservative_tokens)
    draft = deepcopy({key: state["answer"][key] for key in AgentAnswer.model_fields if key in state["answer"]})
    # Preserve every assertion and unknown, but omit repeated per-claim caveats
    # and suggested actions. The complete candidate remains in the action ledger.
    draft = {key: draft[key] for key in ("summary", "claims", "unknowns", "completeness") if key in draft}
    for claim in draft.get("claims", []):
        claim.pop("limitations", None)
    context = {
        "semantic_review": REVIEW_VERSION,
        "fact_format": "catalog",
        "question": report.get("question", ""),
        "base": report["base"],
        "head": report["head"],
        "draft": draft,
        "source_pairs": [],
        "source_records": [],
        "coverage": {"available_pairs": 0, "included_pairs": 0, "omitted_pairs": 0, "omitted_citations": 0},
        "execution_refs": deepcopy(state["answer"].get("execution_refs", [])),
        "execution_observations": state["answer"].get("execution_observations", []),
        "draft_projection": "All assertions/unknowns retained; unread IDs counted and withheld. Full draft/caveats retained in ledger.",
        "test_status": report.get("test_plan", {}).get("status"),
        "total_diff_hunks": sum(len(c["hunks"]) for c in report.get("changes", [])),
        "pair_catalog_limit": 64,
    }
    context["execution_refs"] += [ref for c in draft.get("claims", []) for ref in c.get("execution_refs", [])]
    targets = [None, *[claim["claim_id"] for claim in draft.get("claims", [])]]
    context["review_target_ids"] = targets
    schema = ReviewCatalogPatch.model_json_schema()
    schema["properties"]["checks"].update(minItems=len(targets), maxItems=len(targets))
    target_schema = schema["$defs"]["ReviewCatalogCheck"]
    target_schema["properties"]["claim_id"]["enum"] = targets
    target_schema["required"] = list(dict.fromkeys([*target_schema["required"], "claim_id"]))
    schemas = {"finish": schema}
    requirements = review_requirements(runtime.store, report, state["answer"])

    def wire():
        view = deepcopy(context)
        supplied = {v["evidence_id"] for record in view.get("source_records", []) for v in record["evidence_views"]}
        catalog = fact_catalog(view["source_records"], report)
        view["fact_catalog"] = catalog
        view["review_targets"] = review_readiness(requirements, supplied, {f["side"] for f in catalog})
        schemas["finish"]["$defs"]["ReviewCatalogFact"]["properties"]["fact_id"]["enum"] = [
            f["fact_id"] for f in catalog
        ] or ["NO_FACT_AVAILABLE"]
        for record in view["source_records"]:
            record["numbered_source"] = "\n".join(
                f"{record['start'] + i}: {line}" for i, line in enumerate(record.pop("source").split("\n"))
            )
        for claim in view["draft"].get("claims", []):
            omitted = 0
            for field in ("evidence_ids", "counterevidence_ids"):
                values = claim.get(field, [])
                omitted += len([eid for eid in values if eid not in supplied])
                claim[field] = [eid for eid in values if eid in supplied]
            if omitted:
                claim["unread_reference_count"] = omitted
        return provider.prepare(view, schemas, [], state["budget"]["output_tokens"])

    if bound(wire()) > remaining:
        raise RepoScopeError("review_budget", "Draft and review contract do not fit remaining budget")
    sources = ReviewSources(runtime.store, report)
    ids = list(
        dict.fromkeys(
            eid
            for claim in draft.get("claims", [])
            for field in ("evidence_ids", "counterevidence_ids")
            for eid in claim.get(field, [])
        )
    )
    context["coverage"] = {
        "available_pairs": 64,
        "included_pairs": 64,
        "omitted_pairs": 64,
        "omitted_citations": 320,
        "support_groups_added": 64,
    }

    def admit(eids, pair=None):
        previous = sources.snapshot()
        for eid in eids:
            sources.add(eid)
        context["source_records"] = sources.records()
        if pair is not None:
            context["source_pairs"].append(
                {
                    "path": pair["path"],
                    **({"old_path": pair["old_path"]} if pair["old_path"] != pair["path"] else {}),
                    "ranges": pair.get("hunk_ranges", [pair["ranges"]]),
                    **{
                        side: (
                            {"evidence_id": pair[side]["evidence_id"]} if "evidence_id" in pair[side] else pair[side]
                        )
                        for side in ("base", "head")
                    },
                }
            )
        if bound(wire()) <= remaining:
            return True
        sources.values = previous
        context["source_records"] = sources.records()
        if pair is not None:
            context["source_pairs"].pop()
        return False

    # Each claim's references get a chance before optional expansions. No source slicing.
    for claim in draft.get("claims", []):
        group = list(dict.fromkeys(claim.get("evidence_ids", []) + claim.get("counterevidence_ids", [])))
        if not admit(group):
            for eid in group:
                admit([eid])
    pairs = list(source_pairs(runtime.journal, report))
    included = 0
    for preferred, fallback in pairs:
        minimal = fallback or preferred
        eids = [minimal[side]["evidence_id"] for side in ("base", "head") if "source" in minimal[side]]
        if admit(eids, minimal):
            included += 1
    support = 0
    for group in sources.supplement_groups(ids):
        if set(group) - sources.values.keys() and admit(group):
            support += 1
    # Whole changed symbols can expose consumers beyond the bounded diff excerpt.
    for preferred, fallback in pairs:
        if fallback is not None:
            group = [preferred[side]["evidence_id"] for side in ("base", "head") if "source" in preferred[side]]
            if set(group) - sources.values.keys() and admit(group):
                support += 1
    for eid in ids:
        if eid not in sources.values:
            admit([eid])  # A later covering body may make the original view cheap to include.
    allowed = set(sources.values)
    context["coverage"] = {
        "available_pairs": len(pairs),
        "included_pairs": included,
        "omitted_pairs": len(pairs) - included,
        "omitted_citations": len(set(ids) - allowed),
        "support_groups_added": support,
    }
    if not allowed and not context["execution_observations"]:
        raise RepoScopeError("review_no_evidence", "No complete source unit or execution observation fits")
    request = wire()
    upper = bound(request)
    if upper > remaining:
        raise RepoScopeError("review_budget", "Review exceeds remaining budget")
    return request, {
        "request_upper_bound": upper,
        "available_tools": ["finish"],
        "review_version": REVIEW_VERSION,
        "fact_format": "catalog",
        "fact_catalog": fact_catalog(context["source_records"], report),
        "coverage": context["coverage"],
        "supplied_evidence_ids": sorted(allowed),
        "supplied_execution_refs": context["execution_refs"],
        "review_targets": review_readiness(
            requirements, allowed, {f["side"] for f in fact_catalog(context["source_records"], report)}
        ),
    }


def review_answer(runtime):
    """One ledger-accounted review; retain the draft on failure and never auto-retry."""
    state, journal = runtime.state, runtime.journal
    action_id = digest([runtime.run_id, "semantic_review", REVIEW_VERSION])
    action = journal.action(action_id)
    draft = state["answer"]
    audit = {
        "status": "pending",
        "reviewer_kind": "model",
        "independent": False,
        "formal_scoring_allowed": False,
        "version": REVIEW_VERSION,
        "draft_hash": digest(draft),
        "action_id": action_id,
    }
    if action and action["status"] == "reserved":
        runtime.save(
            semantic_review={**audit, "status": "response_unknown"},
            phase="needs_attention",
            reason="model_response_unknown",
        )
        return
    if action:
        receipt, packing = action["result"], action["request"]["packing"]
    else:
        usage = runtime.usage()
        if state["features"]["single_shot"] or usage["decisions"] >= state["budget"]["decisions"]:
            runtime.save(semantic_review={**audit, "status": "skipped", "reason": "decision_budget"}, phase="done")
            return
        try:
            wire, packing = prepare_review(runtime, state["budget"]["tokens"] - usage["charged_tokens"])
            runtime.save(references=dict(runtime.reference_codec.references))
            # Existing reserved/settled actions are handled above; this gate may
            # only skip a NEW request, never relabel or refund a dispatched one.
            targets = review_readiness(
                review_requirements(runtime.store, runtime.report, draft),
                packing["supplied_evidence_ids"],
                {f["side"] for f in packing["fact_catalog"]},
            )
            if not all("replace" in target["allowed_decisions"] for target in targets):
                audit.update(
                    status="skipped",
                    reason="source_coverage_blocks_revision",
                    coverage=packing["coverage"],
                    review_targets=targets,
                    prepared_wire_artifact_id=journal.artifact(runtime.run_id, wire),
                )
                runtime.save(semantic_review=audit, phase="done")
                journal.event(runtime.run_id, "review", "semantic_review_skipped", **audit)
                return
            timeout = min(25, state["budget"]["active_seconds"] - runtime.usage()["active_seconds"])
            if timeout <= 0:
                raise RepoScopeError("review_budget", "No active-time budget for review")
            request = {
                "wire_hash": digest(wire),
                "wire_artifact_id": digest(wire),
                "model": runtime.provider.model,
                "packing": packing,
                "purpose": REVIEW_VERSION,
            }
            journal.artifact(runtime.run_id, wire)
            acquired = journal.reserve(
                runtime.run_id, action_id, "model", request, state["budget"], packing["request_upper_bound"], timeout
            )
            if not acquired:
                runtime.save(
                    semantic_review={**audit, "status": "response_unknown"},
                    phase="needs_attention",
                    reason="model_response_unknown",
                )
                return
        except RepoScopeError as exc:
            runtime.save(semantic_review={**audit, "status": "skipped", "reason": exc.code}, phase="done")
            return
        runtime.fault("before_review_model")
        started = time.monotonic()
        try:
            decision = runtime.provider.decide_wire(wire, timeout)
            if state["features"]["compact_references"]:
                decision.arguments = runtime.reference_codec.transform(decision.arguments, decode=True)
            receipt = {**(runtime.provider.last_receipt or {}), "decision": decision.model_dump()}
        except RepoScopeError as exc:
            receipt = {**(runtime.provider.last_receipt or {}), "error_code": exc.code}
        elapsed = time.monotonic() - started
        runtime._measured_action_seconds += elapsed
        runtime.fault("after_review_model_before_receipt")
        journal.settle(action_id, receipt, elapsed, "failed" if receipt.get("error_code") else "completed")
    runtime.fault("after_review_receipt")
    audit.update(coverage=packing["coverage"], supplied_evidence_ids=packing["supplied_evidence_ids"])
    audit["review_targets"] = packing.get("review_targets", [])
    try:
        if receipt.get("error_code"):
            raise RepoScopeError(receipt["error_code"], "Review model request failed")
        decision = receipt["decision"]
        if decision["tool"] != "finish":
            raise RepoScopeError("invalid_tool", "Review can only revise the answer")
        answer, checks = apply_review_patch(runtime.store, runtime.report, draft, decision["arguments"], packing)
    except (RepoScopeError, ValidationError) as exc:
        audit.update(status="failed", reason=getattr(exc, "code", "invalid_answer"))
        runtime.save(semantic_review=audit, phase="done")
    else:
        audit.update(
            status="completed",
            revised_hash=digest(answer),
            changed=digest(answer) != digest(draft),
            checks=checks,
            unreviewed_targets=sum(c["decision"] == "unreviewed" for c in checks),
        )
        runtime.save(answer=answer, semantic_review=audit, phase="done")
    journal.event(runtime.run_id, "review", "semantic_review_finished", **audit)
