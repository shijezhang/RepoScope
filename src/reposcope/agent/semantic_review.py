"""Optional, budgeted model revision; never a semantic truth or human-gold gate."""

import time
from copy import deepcopy

from pydantic import ValidationError

from reposcope.agent.change_evidence import cached_changes
from reposcope.agent.contracts import AgentAnswer
from reposcope.agent.verifier import validate_answer, validate_evidence
from reposcope.config import RepoScopeError
from reposcope.llm.investigation import conservative_tokens
from reposcope.models import digest

REVIEW_VERSION = "source-review-v1"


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
        "question": report.get("question", ""),
        "base": report["base"],
        "head": report["head"],
        "draft": draft,
        "source_pairs": [],
        "cited_sources": [],
        "coverage": {"available_pairs": 0, "included_pairs": 0, "omitted_pairs": 0, "omitted_citations": 0},
        "execution_refs": deepcopy(state["answer"].get("execution_refs", [])),
        "execution_observations": state["answer"].get("execution_observations", []),
        "draft_projection": "All summary/claim assertions and unknowns retained; per-claim limitations and next_steps omitted. Full draft retained in ledger.",
        "test_status": report.get("test_plan", {}).get("status"),
        "total_diff_hunks": sum(len(c["hunks"]) for c in report.get("changes", [])),
        "pair_catalog_limit": 64,
    }
    context["execution_refs"] += [ref for c in draft.get("claims", []) for ref in c.get("execution_refs", [])]
    schemas = {"finish": AgentAnswer.model_json_schema()}

    def wire():
        return provider.prepare(context, schemas, [], state["budget"]["output_tokens"])

    if bound(wire()) > remaining:
        raise RepoScopeError("review_budget", "Draft and review contract do not fit remaining budget")
    # Reserve a small explicit coverage receipt before admitting complete source units.
    context["coverage"] = {"available_pairs": 64, "included_pairs": 64, "omitted_pairs": 64, "omitted_citations": 160}
    allowed = set()
    total = included = 0
    for preferred, fallback in source_pairs(runtime.journal, report):
        total += 1
        for pair in [preferred] + ([fallback] if fallback is not None else []):
            context["source_pairs"].append(pair)
            if bound(wire()) <= remaining:
                included += 1
                allowed.update(pair[side]["evidence_id"] for side in ("base", "head") if "source" in pair[side])
                break
            context["source_pairs"].pop()
    ids = list(
        dict.fromkeys(
            eid
            for claim in draft.get("claims", [])
            for field in ("evidence_ids", "counterevidence_ids")
            for eid in claim.get(field, [])
        )
    )
    omitted = 0
    for eid in ids:
        if eid in allowed:
            continue
        source = {"evidence_id": eid, **validate_evidence(runtime.store, report, eid)}
        context["cited_sources"].append(source)
        if bound(wire()) <= remaining:
            allowed.add(eid)
        else:
            context["cited_sources"].pop()
            omitted += 1
    context["coverage"] = {
        "available_pairs": total,
        "included_pairs": included,
        "omitted_pairs": total - included,
        "omitted_citations": omitted,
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
        "coverage": context["coverage"],
        "supplied_evidence_ids": sorted(allowed),
        "supplied_execution_refs": context["execution_refs"],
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
    try:
        if receipt.get("error_code"):
            raise RepoScopeError(receipt["error_code"], "Review model request failed")
        decision = receipt["decision"]
        if decision["tool"] != "finish":
            raise RepoScopeError("invalid_tool", "Review can only revise the answer")
        answer = validate_answer(runtime.store, runtime.report, decision["arguments"])
        cited = {
            eid
            for c in answer["claims"]
            for field in ("evidence_ids", "counterevidence_ids")
            for eid in c.get(field, [])
        }
        if cited - set(packing["supplied_evidence_ids"]):
            raise RepoScopeError("review_unseen_evidence", "Review cites evidence whose body was not supplied")
        refs = answer["execution_refs"] + [ref for c in answer["claims"] for ref in c.get("execution_refs", [])]
        if any(ref not in packing["supplied_execution_refs"] for ref in refs):
            raise RepoScopeError(
                "review_unseen_execution", "Review cites an execution not supplied in the draft observations"
            )
    except (RepoScopeError, ValidationError) as exc:
        audit.update(status="failed", reason=getattr(exc, "code", "invalid_answer"))
        runtime.save(semantic_review=audit, phase="done")
    else:
        audit.update(status="completed", revised_hash=digest(answer), changed=digest(answer) != digest(draft))
        runtime.save(answer=answer, semantic_review=audit, phase="done")
    journal.event(runtime.run_id, "review", "semantic_review_finished", **audit)
