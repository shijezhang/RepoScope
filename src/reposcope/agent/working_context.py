"""Budget-admitted context with immutable result references and explicit omissions."""

from copy import deepcopy

from reposcope.agent.artifact_context import source_metadata_view
from reposcope.agent.change_evidence import bounded_window, cached_changes
from reposcope.agent.relation_context import UNRESOLVED_SCOPE, call_neighbors, neighbor_summary
from reposcope.config import RepoScopeError
from reposcope.llm.investigation import conservative_tokens
from reposcope.llm.messages import compact_json
from reposcope.models import digest, symbol_label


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
                    "snapshot_id": hit["symbol"]["snapshot_id"],
                    "path": hit["symbol"]["path"],
                    "qualname": hit["symbol"]["qualname"],
                    "evidence_id": hit["evidence_id"],
                }
                for hit in data.get("hits", [])[:3]
            ],
            "omitted_hits": max(0, len(data.get("hits", [])) - 3),
            "match_scope": "Symbol matches, not call sites or caller counts; inspect source or CALLS edges.",
        }
    elif (
        row["tool"] in {"get_neighbors", "find_paths", "read_result"}
        and isinstance(data, dict)
        and "source_evidence" in data
        and ("relations" in data or "paths" in data)
    ):
        # Keep whole edges/paths, not sliced code or invented graph facts.
        projected = deepcopy(data)
        projected["context_projection"] = "bounded graph records; full result retained in artifact"
        for field, limit in (("relations", 3), ("paths", 1), ("unresolved", 2)):
            if field in data:
                values = data[field]
                if field == "relations" and data.get("neighbor_query"):
                    values = sorted(values, key=lambda edge: edge["relation_type"] != "CALLS")
                projected[field] = values[:limit]
                projected[field + "_returned"] = len(data[field])
                projected[field + "_omitted_from_context"] = max(0, len(data[field]) - limit)
        selected_edges = projected.get("relations", []) + [edge for path in projected.get("paths", []) for edge in path]
        ids = {row.get("arguments", {}).get(field) for field in ("symbol_id", "source_id", "target_id")}
        query = data.get("neighbor_query")
        if query:
            if result.get("artifact_id"):
                projected["query_ref"] = {"artifact_id": result["artifact_id"]}
            ids.add(query["symbol_id"])
            projected["relationship_summary"] = neighbor_summary(
                projected["relations"],
                query["direction"],
                scope="displayed_static_edges",
                edges_omitted=data.get("truncated", False) or projected.get("relations_omitted_from_context", 0) > 0,
            )
        ids.update(edge[field] for edge in selected_edges for field in ("source_id", "target_id"))
        refs = [ref for ref in data["source_evidence"] if ref["symbol_id"] in ids]
        if query:
            projected["call_neighbors"] = call_neighbors(projected["relations"], query, refs)
            if result.get("artifact_id"):
                indices = {digest(edge): i for i, edge in enumerate(data["relations"])}
                for neighbor in projected["call_neighbors"]:
                    neighbor["relation_ref"] = {
                        "artifact_id": result["artifact_id"],
                        "edge_index": indices[digest(projected["relations"][neighbor["edge_index"]])],
                    }
        projected["source_evidence"] = refs
        projected["source_evidence_omitted_from_context"] = len(data["source_evidence"]) - len(refs)
        projected["evidence_ids"] = list(
            dict.fromkeys(
                [ref["evidence_id"] for ref in refs]
                + [r["source_excerpt"]["evidence_id"] for r in projected.get("unresolved", []) if "source_excerpt" in r]
            )
        )
        result["data"] = projected
        result["evidence_ids"] = projected["evidence_ids"]
        result["context_projection"] = True
    view["result"] = {
        key: value
        for key, value in result.items()
        if key
        in {
            "status",
            "data",
            "evidence_ids",
            "artifact_id",
            "error_code",
            "truncated",
            "payload_offloaded",
            "context_projection",
        }
    }
    return view


def prepare_context(report, state, provider, schemas, remaining, journal):
    from reposcope.agent.reference_migration import prepare_migration

    if set(schemas) == {"finish"} and (state.get("feedback") or {}).get("reference_repair_draft_json"):
        migrated = prepare_migration(report, state, provider, remaining, journal)
        if migrated is not None:
            return migrated
    schemas = deepcopy(schemas)
    if "finish" in schemas and "InvestigationClaim" in schemas["finish"].get("$defs", {}):
        definitions = schemas["finish"]["$defs"]
        properties = definitions["InvestigationClaim"]["properties"]
        query_available = any(
            row["tool"] == "get_neighbors" and row["result"]["status"] in {"ok", "cached"}
            for row in state.get("history", [])
        )
        if not query_available:
            properties.pop("query_refs", None)
            properties["kind"]["enum"] = [k for k in properties["kind"]["enum"] if k != "query"]
            definitions.pop("QueryReference", None)
        else:
            properties["query_refs"]["description"] = (
                "Copy query_ref for observed query scope/counts. A handles never belong in evidence_ids; empty is not proof of absence."
            )
        relation_available = any(
            row["tool"] == "get_neighbors"
            and row["result"]["status"] in {"ok", "cached"}
            and isinstance(row["result"].get("data"), dict)
            and any(e["relation_type"] == "CALLS" for e in row["result"]["data"].get("relations", []))
            for row in state.get("history", [])
        )
        if not relation_available:
            properties.pop("relation_refs", None)
            properties["kind"]["enum"] = [k for k in properties["kind"]["enum"] if k != "relation"]
            definitions.pop("RelationReference", None)
        else:
            properties["relation_refs"]["description"] = (
                "For static CALLS claims use kind=relation and copy displayed relation_ref. No absence/runtime proof."
            )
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
        "planning_stage": "initial" if state.get("initial_plan_pending") else "revision",
        "execution_policy": state.get("execution_policy", "read_only"),
        "features": state.get("features", {}),
        "base": report["base"],
        "head": report["head"],
        "test_plan": {key: report["test_plan"][key] for key in ("plan_id", "status")},
        "changed_files": [{"path": item["path"], "status": item["status"]} for item in report.get("changes", [])[:12]],
        "changed_files_total": len(report.get("changes", [])),
        "changed_hunks": [],
        "changed_hunks_total": sum(len(c["hunks"]) for c in report.get("changes", [])),
        "changed_hunks_omitted": sum(len(c["hunks"]) for c in report.get("changes", [])),
        "change_catalog": [],
        "validation_authorized": (state.get("approval") or state["authorization"])["status"] == "approved",
        "plan": {
            "next_action": plan["next_action"],
            "hypotheses": [
                {key: hypothesis[key] for key in ("hypothesis_id", "statement", "status")}
                for hypothesis in plan["hypotheses"]
            ],
        },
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
        "repo_map_scope": "Ranked navigation, not caller evidence or exhaustive listing.",
        "active_evidence": [],
        "entity_memory": [],
        "omitted_results": [],
        "feedback": state.get("feedback"),
        "budget": {"remaining_tokens": remaining, "output_reserve": state["budget"]["output_tokens"]},
    }
    finalizing = set(schemas) == {"finish"}
    reference_repair = finalizing and bool((state.get("feedback") or {}).get("reference_repair_draft_json"))
    if reference_repair:
        context["reference_repair_draft_json"] = state["feedback"]["reference_repair_draft_json"]
        context["reference_repair_hints"] = state["feedback"].get("reference_repair_hints", [])
    if state.get("initial_plan_pending"):
        # Let the model plan the actual question, not copy generic seed hypotheses.
        context["plan"] = {"goal": report.get("question", ""), "hypotheses": []}
    if finalizing:
        # Finalization needs evidence and constraints, not duplicated control instructions.
        context.pop("features", None)
        context["plan"] = {"hypotheses": []}
        context["feedback"] = {
            key: value
            for key, value in (state.get("feedback") or {}).items()
            if key in {"error_code", "error_message"} and value is not None
        }
        for key in ("plan", "planning_stage", "assessment", "validation_authorized", "budget", "inherited_source_ids"):
            context.pop(key, None)
        if not context.get("prior_question"):
            context.pop("prior_question", None)
        if execution_feedback:
            context.pop("execution_refs", None)
            context.pop("test_plan", None)
        context.pop("run_id", None)
        unresolved = [
            gap["question"]
            for hypothesis in state["plan"]["hypotheses"]
            for gap in hypothesis["gaps"]
            if not gap["resolved"]
        ]
        if unresolved and not reference_repair:
            context["unresolved_questions"] = unresolved
    history = []
    symbols = list(state.get("known_symbols", {}).values())
    query = report.get("question", "").lower()
    symbols.sort(
        key=lambda row: (
            -int(bool(row.get("qualname")) and row["qualname"].split(".")[-1].lower() in query),
            row["path"],
            row["qualname"],
            row["snapshot_id"],
        )
    )
    if (not finalizing or not execution_feedback) and not reference_repair:
        context["entity_memory"] = [
            {
                "symbol_id": row["symbol_id"],
                "snapshot_id": row["snapshot_id"],
                "label": symbol_label(row["path"], row["qualname"]),
                "evidence_id": row["evidence_id"],
            }
            for row in symbols[:8]
        ]
    output = state["budget"]["output_tokens"]
    admission_limit = remaining

    def wire():
        sent = {key: value for key, value in context.items() if value not in (None, [], {})} if finalizing else context
        return provider.prepare(sent, schemas, history, output)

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
    seen = set()
    changed = [item for item in report.get("impacts", []) if item["distance"] == 0]
    question = report.get("question", "").lower()
    changed.sort(
        key=lambda item: (
            -int(bool(item["symbol"]["qualname"]) and item["symbol"]["qualname"].split(".")[-1].lower() in question),
            item["symbol"]["end"] - item["symbol"]["start"],
            item["side"],
        )
    )

    def source_unit(eid):
        value = journal.store.get("evidence", eid)
        symbols = [
            {"symbol_id": item["symbol"]["symbol_id"], "qualname": item["symbol"]["qualname"]}
            for item in report.get("impacts", [])
            if item["evidence_id"] == eid
        ]
        return {"evidence_id": eid, "symbols": symbols, **value}

    # Actual diff windows precede broad impact seeds and repo-map candidates.
    # Reserve evidence room even when tool schemas already exceed the normal packing target.
    # Latest observation remains mandatory; older history is admitted only afterward.
    admission_limit = min(remaining, max(admission_limit, request_bound(wire()) + 4096))
    entries = cached_changes(journal, report)
    source_limit = admission_limit
    # Do not let source windows consume the entire navigation budget.
    if not finalizing and len(entries) > 1:
        admission_limit = max(request_bound(wire()), admission_limit - 600)
    for pair, _ in entries:
        if not any("evidence_id" in pair[side] for side in ("base", "head")):
            continue
        admitted = pair
        context["changed_hunks"].append(admitted)
        covered = len(pair.get("hunk_indices", [pair["hunk_index"]]))
        context["changed_hunks_omitted"] -= covered
        if not fits():
            if any("complete_owner" in pair[side] or "complete_statement" in pair[side] for side in ("base", "head")):
                admitted = bounded_window(journal.store, report, pair)
                context["changed_hunks"][-1] = admitted
            if not fits():
                context["changed_hunks"].pop()
                context["changed_hunks_omitted"] += covered
                admitted = None
        if admitted is not None:
            seen.update(admitted[side]["evidence_id"] for side in ("base", "head") if "evidence_id" in admitted[side])
        if len(context["changed_hunks"]) == 4:
            break
    admission_limit = source_limit
    if not finalizing:
        for pair, artifact_id in entries:
            if pair in context["changed_hunks"]:
                continue
            context["change_catalog"].append(
                {
                    "path": pair["path"],
                    "hunk_index": pair["hunk_index"],
                    "hunk_indices": pair.get("hunk_indices", [pair["hunk_index"]]),
                    "owners": pair["owners"],
                    "artifact_id": artifact_id,
                    "meaning": "Unread paired source window; use read_result before making claims",
                }
            )
            if not fits():
                context["change_catalog"].pop()
            if len(context["change_catalog"]) == 4:
                break
    omitted = []
    first_observation = True
    for row in reversed(state.get("history", [])):
        if row["tool"] == "update_plan":
            continue  # The current authoritative plan is already in context; retain the receipt in the journal.
        if row["tool"] == "read_evidence" and row["arguments"].get("evidence_id") in seen:
            continue
        if finalizing and execution_feedback and row["tool"] in {"run_tests", "get_test_result", "get_test_candidates"}:
            continue  # Current executor observations above already retain the authoritative result.
        candidate = observation_view(row)
        result = candidate["result"]
        if result.get("artifact_id") and result.get("payload_offloaded") and not result.get("context_projection"):
            candidate["result"] = {
                key: result.get(key) for key in ("status", "artifact_id", "evidence_ids", "error_code", "truncated")
            }
            candidate["result"]["meaning"] = "Full result omitted; read_result or read_evidence before using details"
        history.insert(0, candidate)
        if first_observation:
            # Returning an observation to the controller but never admitting it to
            # the next request creates blind repeats. Preserve a whole latest unit.
            needed = request_bound(wire())
            while needed > remaining and context["change_catalog"]:
                context["change_catalog"].pop()
                needed = request_bound(wire())
            while needed > remaining and len(context["changed_hunks"]) > 1:
                removed = context["changed_hunks"].pop()
                context["changed_hunks_omitted"] += len(removed.get("hunk_indices", [removed["hunk_index"]]))
                seen.difference_update(
                    removed[side]["evidence_id"] for side in ("base", "head") if "evidence_id" in removed[side]
                )
                needed = request_bound(wire())
            if (
                needed > remaining
                and row["tool"] in {"read_evidence", "read_result"}
                and candidate["result"].get("status") in {"ok", "cached"}
            ):
                payload = candidate["result"].get("data")
                projected, omitted_bodies = source_metadata_view(payload)
                if omitted_bodies:
                    candidate["result"]["data"] = projected
                    candidate["result"]["source_body_omitted"] = True
                    candidate["result"]["omitted_source_bodies"] = omitted_bodies
                    candidate["result"]["meaning"] = (
                        "Source bodies did not fit this request; metadata/pointers only, not inspected evidence. Whole bodies remain in the artifact. Read individual evidence IDs for a smaller unit."
                    )
                    needed = request_bound(wire())
                if needed > remaining and candidate["result"].get("artifact_id"):
                    original = candidate["result"]
                    ids = original.get("evidence_ids", [])
                    candidate["result"] = {
                        "status": original["status"],
                        "artifact_id": original["artifact_id"],
                        "evidence_ids": ids[:6],
                        "evidence_ids_total": len(ids),
                        "payload_offloaded": True,
                        "payload_not_in_prompt": True,
                        "meaning": "Latest tool returned successfully, but its payload did not fit. Pointer only; contents were not inspected. Do not infer facts or absence from this receipt.",
                    }
                    needed = request_bound(wire())
            if needed > remaining:
                raise RepoScopeError("budget_exceeded", "Latest observation and tool contracts need a smaller tool set")
            admission_limit = max(admission_limit, needed)
            first_observation = False
        if not fits():
            compact = retained_call_observation(row)
            navigation = list(context["entity_memory"])
            if compact is not None:
                history[0] = compact
                # Proven observations precede symbol navigation, while the latest
                # receipt and source windows retain their existing guarantees.
                while not fits() and context["entity_memory"]:
                    context["entity_memory"].pop()
            if compact is not None and fits():
                continue
            context["entity_memory"] = navigation
            history.pop(0)
            omitted.append(
                {
                    "call_id": row["call_id"],
                    "tool": row["tool"],
                    "artifact_id": row["result"].get("artifact_id"),
                    "evidence_ids": row["result"].get("evidence_ids", []),
                }
            )
        if reference_repair:
            break  # Preserve the latest receipt, not a second copy of the whole investigation.
    # Add compact pointers to omitted history when affordable. They are not factual summaries.
    for item in omitted:
        context["omitted_results"].append(item)
        if not fits():
            context["omitted_results"].pop()
    if finalizing and not execution_feedback and not context["changed_hunks"]:
        for side in ("base", "head"):
            candidate = next((item for item in changed if item["side"] == side), None)
            if candidate and candidate["evidence_id"] not in seen:
                unit = source_unit(candidate["evidence_id"])
                context["active_evidence"].append(unit)
                needed = request_bound(wire())
                if needed <= remaining:
                    admission_limit = max(admission_limit, needed)
                    seen.add(candidate["evidence_id"])
                else:
                    context["active_evidence"].pop()
    source_ids = [item["evidence_id"] for item in changed]
    for hypothesis in state["plan"]["hypotheses"]:
        source_ids += hypothesis["evidence_ids"] + hypothesis["counterevidence_ids"]
    for eid in source_ids:
        if eid in seen:
            continue
        seen.add(eid)
        context["active_evidence"].append(source_unit(eid))
        if not fits():
            context["active_evidence"].pop()
    detailed_hypotheses = 0
    if not finalizing and not state.get("initial_plan_pending"):
        for index, hypothesis in enumerate(plan["hypotheses"]):
            minimal = context["plan"]["hypotheses"][index]
            context["plan"]["hypotheses"][index] = hypothesis
            if not fits():
                context["plan"]["hypotheses"][index] = minimal
            else:
                detailed_hypotheses += 1
    for row in [] if reference_repair else state.get("repo_map", []):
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
        "included_change_hunks": sum(
            len(pair.get("hunk_indices", [pair["hunk_index"]])) for pair in context["changed_hunks"]
        ),
        "included_change_windows": len(context["changed_hunks"]),
        "omitted_change_hunks": context["changed_hunks_omitted"],
        "change_catalog_entries": len(context["change_catalog"]),
        "change_catalog_limit": 64,
        "omitted_hypotheses": len(plan["hypotheses"]) - len(context.get("plan", {}).get("hypotheses", [])),
        "hypothesis_details_omitted": len(plan["hypotheses"]) - detailed_hypotheses,
        "remaining_tokens": remaining,
        "reference_repair_context": reference_repair,
        "omitted_source_bodies": sum(r["result"].get("omitted_source_bodies", 0) for r in history),
        "pointer_only_results": sum(bool(r["result"].get("payload_not_in_prompt")) for r in history),
    }


def retained_call_observation(row):
    """Small factual projection of an observed graph, never an LLM memory summary."""
    result = row["result"]
    data = result.get("data")
    if result.get("status") not in {"ok", "cached"} or not isinstance(data, dict):
        return None
    query = data.get("neighbor_query")
    if not query or "source_evidence" not in data or not result.get("artifact_id"):
        return None
    neighbors = call_neighbors(data["relations"], query, data["source_evidence"])
    for neighbor in neighbors:
        neighbor["relation_ref"] = {"artifact_id": result["artifact_id"], "edge_index": neighbor["edge_index"]}
    unresolved = []
    for diagnostic in data.get("unresolved", []):
        if len(compact_json(unresolved + [diagnostic]).encode()) <= 1600:
            unresolved.append(deepcopy(diagnostic))
        if len(unresolved) == 2:
            break
    view = deepcopy(row)
    view.pop("summary", None)
    view["result"] = {
        "status": result["status"],
        "artifact_id": result["artifact_id"],
        "context_projection": True,
        "data": {
            "neighbor_query": deepcopy(query),
            "query_ref": {"artifact_id": result["artifact_id"]},
            "call_neighbors": neighbors[:3],
            "call_neighbors_omitted": max(0, len(neighbors) - 3),
            "query_truncated": data.get("truncated", False),
            "edge_index_scope": "artifact.relations",
            "meaning": "Only this query's symbol/version/direction. Neighbor bodies/non-call edges omitted; empty is not proof of no callers.",
        },
    }
    if data.get("unresolved"):
        view["result"]["data"].update(
            unresolved=unresolved,
            unresolved_scope=UNRESOLVED_SCOPE,
            unresolved_source_scope=data.get("unresolved_source_scope", "Source bodies not supplied"),
            unresolved_omitted=max(0, data.get("unresolved_total", len(data.get("unresolved", []))) - len(unresolved)),
        )
    return view
