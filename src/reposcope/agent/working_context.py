"""Budget-admitted context with immutable result references and explicit omissions."""

from copy import deepcopy

from reposcope.config import RepoScopeError
from reposcope.llm.investigation import conservative_tokens


def observation_view(row):
    """Loss-aware deterministic projection; original result remains content-addressed."""
    view = deepcopy(row)
    result = view["result"]
    data = result.get("data")
    if row["tool"] == "get_test_candidates" and isinstance(data, dict):
        result["data"] = {
            key: data.get(key)
            for key in ("plan_id", "status", "collection_required", "nodeids_total", "nodeids_truncated")
        }
        result["data"]["nodeids"] = data.get("nodeids", [])[:3]
        result["data"]["meaning"] = (
            "collection_required means not collected yet; run_tests performs collection and validation"
        )
    elif row["tool"] in {"search_code", "find_symbol"} and isinstance(data, dict):
        result["data"] = {
            "retrieval": data.get("retrieval"),
            "total_hits": len(data.get("hits", [])),
            "hits": [
                {
                    "symbol_id": hit["symbol"]["symbol_id"],
                    "path": hit["symbol"]["path"],
                    "qualname": hit["symbol"]["qualname"],
                    "evidence_id": hit["evidence_id"],
                }
                for hit in data.get("hits", [])[:3]
            ],
            "omitted_hits": max(0, len(data.get("hits", [])) - 3),
        }
    view["result"] = {
        key: value
        for key, value in result.items()
        if key in {"status", "data", "evidence_ids", "artifact_id", "error_code", "truncated"}
    }
    return view


def prepare_context(report, state, provider, schemas, remaining, journal):
    request_bound = getattr(provider, "request_bound", conservative_tokens)
    counting_mode = getattr(getattr(provider, "token_budget", None), "binding", {}).get(
        "mode", "utf8-conservative-upper-bound"
    )
    plan = deepcopy(state["plan"])
    # Compact references, not source strings or the user's question. Full plan stays in the journal.
    for hypothesis in plan["hypotheses"]:
        for field in ("evidence_ids", "counterevidence_ids"):
            original = hypothesis[field]
            hypothesis[field] = original[:2]
            if len(original) > 2:
                hypothesis[field + "_omitted"] = len(original) - 2
        for gap in hypothesis["gaps"]:
            if not gap["resolved"]:
                gap.pop("resolved")
    comparisons = [row for row in report.get("executions", []) if row.get("kind") == "comparison"]
    execution_feedback = None
    if comparisons:
        latest = comparisons[-1]
        comparison = latest.get("comparison", {})
        tests = comparison.get("tests", [])
        execution_feedback = {
            "execution_id": latest.get("execution_id"),
            "kind": "comparison",
            "comparable": comparison.get("comparable", False),
            "total_test_results": len(tests),
            "tests": tests[:10],
            "truncated": len(tests) > 10,
            "meaning": "Actual executor observations; cite execution_refs, not source evidence_ids",
        }
    context = {
        "run_id": report["run_id"],
        "question": report.get("question", ""),
        "features": state.get("features", {}),
        "base": report["base"],
        "head": report["head"],
        "test_plan": {key: report["test_plan"][key] for key in ("plan_id", "status")},
        "changed_files": [{"path": item["path"], "status": item["status"]} for item in report.get("changes", [])[:12]],
        "validation_authorized": (state.get("approval") or state["authorization"])["status"] == "approved",
        "plan": {"next_action": plan["next_action"], "hypotheses": []},
        "assessment": {
            key: value
            for key, value in (state.get("assessment") or {}).items()
            if key not in {"limitations", "meaning"}
        },
        "limitations": report.get("limitations", []),
        "execution_refs": [
            {key: row[key] for key in ("execution_id", "kind") if key in row}
            for row in report.get("executions", [])
            if row.get("execution_id")
        ],
        "execution_feedback": execution_feedback,
        "prior_question": state.get("prior_question"),
        "inherited_source_ids": state.get("inherited_evidence", []),
        "repo_map": [],
        "active_evidence": [],
        "omitted_results": [],
        "feedback": state.get("feedback"),
        "budget": {"remaining_tokens": remaining, "output_reserve": state["budget"]["output_tokens"]},
    }
    finalizing = set(schemas) == {"finish"}
    if finalizing:
        # Finalization needs evidence and constraints, not duplicated control instructions.
        context.pop("features", None)
        context["plan"] = {"hypotheses": []}
        context["feedback"] = {
            key: value for key, value in (state.get("feedback") or {}).items() if key in {"error_code", "error_message"}
        }
    history = []
    output = state["budget"]["output_tokens"]
    admission_limit = remaining

    def wire():
        return provider.prepare(context, schemas, history, output)

    def fits():
        return request_bound(wire()) <= admission_limit

    if not state.get("features", {}).get("context_packing", True):
        context["plan"] = deepcopy(state["plan"])
        context["repo_map"] = state.get("repo_map", [])
        history.extend(deepcopy(state.get("history", [])))
        ids = dict.fromkeys(item["evidence_id"] for item in report.get("impacts", []) if item["distance"] == 0)
        context["active_evidence"] = [{"evidence_id": eid, **journal.store.get("evidence", eid)} for eid in ids]
        if not fits():
            raise RepoScopeError("budget_exceeded", "Uncompressed context exceeds the same frozen budget")
        prepared = wire()
        return prepared, {
            "request_upper_bound": request_bound(prepared),
            "counting_mode": counting_mode,
            "context_packing": False,
            "included_results": len(history),
            "omitted_results": 0,
            "included_source_units": len(context["active_evidence"]),
            "remaining_tokens": remaining,
        }
    if not fits():
        raise RepoScopeError("budget_exceeded", "Essential investigation context exceeds remaining budget")
    # Reserve useful room for later feedback/finalization instead of filling every early request.
    admission_limit = max(request_bound(wire()), min(remaining, 9000))
    omitted = []
    for row in reversed(state.get("history", [])):
        if finalizing and execution_feedback and row["tool"] in {"run_tests", "get_test_result", "get_test_candidates"}:
            continue  # Current executor observations above already retain the authoritative result.
        candidate = observation_view(row)
        result = candidate["result"]
        if result.get("artifact_id") and result.get("truncated"):
            candidate["result"] = {
                key: result.get(key) for key in ("status", "artifact_id", "evidence_ids", "error_code", "truncated")
            }
            candidate["result"]["meaning"] = "Full result omitted; read_result or read_evidence before using details"
        history.insert(0, candidate)
        if not fits():
            history.pop(0)
            omitted.append(
                {
                    "call_id": row["call_id"],
                    "tool": row["tool"],
                    "artifact_id": row["result"].get("artifact_id"),
                    "evidence_ids": row["result"].get("evidence_ids", []),
                }
            )
    # Add compact pointers to omitted history when affordable. They are not factual summaries.
    for item in omitted:
        context["omitted_results"].append(item)
        if not fits():
            context["omitted_results"].pop()
    seen = set()
    changed = [item for item in report.get("impacts", []) if item["distance"] == 0]
    changed.sort(key=lambda item: (item["symbol"]["end"] - item["symbol"]["start"], item["side"]))
    source_ids = [item["evidence_id"] for item in changed]
    for hypothesis in state["plan"]["hypotheses"]:
        source_ids += hypothesis["evidence_ids"] + hypothesis["counterevidence_ids"]
    for eid in source_ids:
        if eid in seen:
            continue
        seen.add(eid)
        value = journal.store.get("evidence", eid)
        context["active_evidence"].append({"evidence_id": eid, **value})
        if not fits():
            context["active_evidence"].pop()
    for hypothesis in plan["hypotheses"]:
        context["plan"]["hypotheses"].append(hypothesis)
        if not fits():
            context["plan"]["hypotheses"].pop()
    for row in state.get("repo_map", []):
        context["repo_map"].append(row)
        if not fits():
            context["repo_map"].pop()
    prepared = wire()
    return prepared, {
        "request_upper_bound": request_bound(prepared),
        "counting_mode": counting_mode,
        "included_results": len(history),
        "omitted_results": len(omitted),
        "included_repo_symbols": len(context["repo_map"]),
        "omitted_repo_symbols": len(state.get("repo_map", [])) - len(context["repo_map"]),
        "included_source_units": len(context["active_evidence"]),
        "omitted_hypotheses": len(plan["hypotheses"]) - len(context["plan"]["hypotheses"]),
        "remaining_tokens": remaining,
    }
