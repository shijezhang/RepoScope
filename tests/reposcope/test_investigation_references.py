import copy
import json

import pytest
from _agent_support import ScriptedProvider, answer, migration_fixture, observed_call_fixture

from reposcope.agent.contracts import AgentAnswer
from reposcope.agent.runtime import AgentRuntime
from reposcope.agent.verifier import validate_answer
from reposcope.analysis.impact import analyze
from reposcope.config import RepoScopeError
from reposcope.indexing.parser import build_snapshot
from reposcope.models import digest


def test_typed_reference_handles_roundtrip_and_reject_cross_kind():
    from reposcope.agent.references import ReferenceCodec

    codec = ReferenceCodec()
    original = {
        "snapshot_id": "snapshot-hash",
        "symbol_id": "symbol-hash",
        "evidence_ids": ["evidence-hash"],
        "source": "do not rewrite S1 inside source text",
    }
    encoded = codec.transform(original)
    assert encoded["symbol_id"] == "S1" and encoded["evidence_ids"] == ["E1"]
    assert ReferenceCodec(codec.references).transform(encoded, decode=True) == original
    with pytest.raises(RepoScopeError, match="Use S"):
        codec.transform({"symbol_id": "E1"}, decode=True)
    with pytest.raises(RepoScopeError, match="does not exist"):
        ReferenceCodec().transform({"symbol_id": "S1"}, decode=True)


def test_entity_memory_keeps_symbol_identity_after_tool_observation(store, investigation):
    runtime = AgentRuntime(store, investigation, ScriptedProvider([]))
    runtime.step()
    snapshot = store.snapshot(investigation["head"]["snapshot_id"])
    total = next(symbol for symbol in snapshot.symbols if symbol.qualname == "total")
    result = runtime.registry.invoke(
        "get_neighbors", {"snapshot_id": snapshot.snapshot_id, "symbol_id": total.symbol_id}, "neighbors"
    )
    runtime.save(phase="assess", latest=result.model_dump())
    runtime.step()
    order = next(symbol for symbol in snapshot.symbols if symbol.qualname == "order")
    remembered = runtime.state["known_symbols"][order.symbol_id]
    assert remembered["snapshot_id"] == snapshot.snapshot_id
    assert remembered["qualname"] == "order"
    assert remembered["evidence_id"]


def test_reference_hints_do_not_guess_or_relax_type_validation():
    from reposcope.agent.references import ReferenceCodec

    codec = ReferenceCodec({"A1": "same-canonical", "E3": "same-canonical", "S4": "symbol"})
    before = dict(codec.references)
    hints = codec.repair_hints({"evidence_ids": ["A1", "S4", "E99"]})
    assert hints[0]["registered_equivalent"] == "E3"
    assert all("registered_equivalent" not in hint for hint in hints[1:])
    assert codec.references == before
    with pytest.raises(RepoScopeError, match="Use E"):
        codec.transform({"evidence_ids": ["A1"]}, decode=True)


@pytest.mark.parametrize("correct_second", [True, False])
def test_final_reference_error_keeps_draft_and_has_only_one_bounded_repair(store, investigation, correct_second):
    value = answer(investigation)
    bad = copy.deepcopy(value)
    bad["arguments"]["claims"][0]["evidence_ids"] = ["A1"]
    provider = ScriptedProvider([bad, value if correct_second else bad])
    runtime = AgentRuntime(store, investigation, provider)
    eid = value["arguments"]["claims"][0]["evidence_ids"][0]
    encoded = runtime.reference_codec.transform({"artifact_id": eid, "evidence_id": eid})
    assert encoded["artifact_id"] == "A1"
    result = runtime.run()
    assert len(provider.calls) == 2
    repaired_context = json.loads(provider.calls[1]["messages"][-1]["content"])
    assert json.loads(repaired_context["reference_repair_draft_json"])["claims"][0]["evidence_ids"] == ["A1"]
    assert repaired_context["reference_repair_hints"][0]["registered_equivalent"] == encoded["evidence_id"]
    assert result["metadata"]["agent"]["context_packing"][-1]["reference_repair_context"] is True
    first = next(row for row in runtime.journal.actions(investigation["run_id"]) if row["kind"] == "model")
    assert first["status"] == "failed" and first["result"]["wire_decision"]["arguments"] == bad["arguments"]
    assert result["metadata"]["agent"]["completion_reason"] == (
        "model_finished" if correct_second else "invalid_reference_type"
    )
    if not correct_second:
        assert result["agent_answer"]["claims"] == []


def test_neighbor_roles_do_not_turn_container_into_caller(store, investigation):
    runtime = AgentRuntime(store, investigation, ScriptedProvider([]))
    snapshot = store.snapshot(investigation["base"]["snapshot_id"])
    order = next(s for s in snapshot.symbols if s.path == "api.py" and s.qualname == "order")
    before = [e.model_dump() for e in snapshot.relations]
    incoming = runtime.registry.invoke(
        "get_neighbors",
        {"snapshot_id": snapshot.snapshot_id, "symbol_id": order.symbol_id, "direction": "incoming"},
        "roles-in",
    )
    summary = incoming.data["relationship_summary"]
    assert summary["call_role"] == "callers" and sum(summary["call_counts"].values()) == 0
    assert summary["non_call_counts"] == {"CONTAINS": 1}
    assert summary["scope"] == "returned_static_edges"
    outgoing = runtime.registry.invoke(
        "get_neighbors",
        {"snapshot_id": snapshot.snapshot_id, "symbol_id": order.symbol_id, "direction": "outgoing"},
        "roles-out",
    )
    assert outgoing.data["relationship_summary"]["call_role"] == "callees"
    assert outgoing.data["relationship_summary"]["call_counts"]["resolved"] == 1
    assert [e.model_dump() for e in store.snapshot(snapshot.snapshot_id).relations] == before


def test_empty_neighbor_artifact_read_keeps_queried_symbol_and_direction():
    from reposcope.agent.working_context import observation_view

    data = {
        "relations": [],
        "truncated": True,
        "neighbor_query": {"symbol_id": "anchor", "direction": "outgoing"},
        "source_evidence": [{"symbol_id": "anchor", "evidence_id": "e-anchor"}],
    }
    view = observation_view(
        {"tool": "read_result", "arguments": {"artifact_id": "a"}, "result": {"status": "ok", "data": data}}
    )
    projected = view["result"]["data"]
    assert projected["source_evidence"] == data["source_evidence"]
    assert projected["relationship_summary"]["call_role"] == "callees"
    assert projected["relationship_summary"]["edges_omitted"] is True
    assert sum(projected["relationship_summary"]["call_counts"].values()) == 0
    assert "not proof" in projected["relationship_summary"]["meaning"]


def test_named_call_neighbors_are_bound_to_edges_not_ranked_symbols(store, investigation):
    runtime = AgentRuntime(store, investigation, ScriptedProvider([]))
    snapshot = store.snapshot(investigation["base"]["snapshot_id"])
    total = next(s for s in snapshot.symbols if s.path == "calc.py" and s.qualname == "total")
    order = next(s for s in snapshot.symbols if s.path == "api.py" and s.qualname == "order")
    result = runtime.registry.invoke(
        "get_neighbors", {"snapshot_id": snapshot.snapshot_id, "symbol_id": total.symbol_id}, "named-in"
    )
    callers = result.data["call_neighbors"]
    assert [c["label"] for c in callers] == ["api.py:order"]
    assert callers[0]["symbol_id"] == order.symbol_id and callers[0]["resolution"] == "resolved"
    edge = result.data["relations"][callers[0]["edge_index"]]
    assert (
        edge["relation_type"] == "CALLS"
        and edge["source_id"] == order.symbol_id
        and edge["target_id"] == total.symbol_id
    )
    assert store.get("evidence", callers[0]["evidence_id"])["snapshot_id"] == snapshot.snapshot_id
    outgoing = runtime.registry.invoke(
        "get_neighbors",
        {"snapshot_id": snapshot.snapshot_id, "symbol_id": order.symbol_id, "direction": "outgoing"},
        "named-out",
    )
    assert [c["label"] for c in outgoing.data["call_neighbors"]] == ["calc.py:total"]


def test_named_call_neighbors_preserve_candidates_and_explicit_missing_references():
    from reposcope.agent.relation_context import call_neighbors

    edge = {"source_id": "caller", "target_id": "target", "relation_type": "CALLS", "resolution": "candidate"}
    query = {"symbol_id": "target", "direction": "incoming", "snapshot_id": "base"}
    rows = call_neighbors([edge], query, [])
    assert rows == [
        {"symbol_id": "caller", "resolution": "candidate", "edge_index": 0, "source_reference_omitted": True}
    ]
    refs = [{"symbol_id": "caller", "snapshot_id": "base", "path": "a.py", "qualname": "maybe", "evidence_id": "e1"}]
    assert call_neighbors([edge], query, refs)[0]["label"] == "a.py:maybe"
    assert call_neighbors([edge], query, refs)[0]["resolution"] == "candidate"
    with pytest.raises(RepoScopeError, match="query"):
        call_neighbors([{**edge, "target_id": "different"}], query, refs)
    with pytest.raises(RepoScopeError, match="snapshot"):
        call_neighbors([edge], query, [{**refs[0], "snapshot_id": "head"}])


def test_named_call_projection_rebuilds_indices_and_does_not_leak_omitted_callers():
    from reposcope.agent.working_context import observation_view

    kinds = ["CONTAINS", "CALLS", "CALLS", "CALLS", "CALLS"]
    edges = [
        {"source_id": f"s{i}", "target_id": "target", "relation_type": kind, "resolution": "resolved"}
        for i, kind in enumerate(kinds)
    ]
    refs = [{"symbol_id": f"s{i}", "path": "a.py", "qualname": f"f{i}", "evidence_id": f"e{i}"} for i in range(5)]
    data = {
        "relations": edges,
        "neighbor_query": {"symbol_id": "target", "direction": "incoming"},
        "source_evidence": refs,
        "call_neighbors": [{"label": "stale or omitted"}],
        "truncated": False,
    }
    original = copy.deepcopy(data)
    projected = observation_view({"tool": "get_neighbors", "arguments": {}, "result": {"status": "ok", "data": data}})[
        "result"
    ]["data"]
    assert [c["label"] for c in projected["call_neighbors"]] == ["a.py:f1", "a.py:f2", "a.py:f3"]
    assert [c["edge_index"] for c in projected["call_neighbors"]] == [0, 1, 2]
    assert projected["relationship_summary"]["edges_omitted"]
    assert data == original


def test_navigation_and_search_views_do_not_claim_caller_provenance(store, investigation):
    from reposcope.agent.contracts import AgentAnswer
    from reposcope.agent.working_context import observation_view, prepare_context

    runtime = AgentRuntime(store, investigation, ScriptedProvider([]))
    runtime._plan()
    wire, _ = prepare_context(
        runtime.report,
        runtime.state,
        runtime.context_provider,
        {"finish": AgentAnswer.model_json_schema()},
        12000,
        runtime.journal,
    )
    context = json.loads(wire["messages"][-1]["content"])
    assert "not caller evidence" in context["repo_map_scope"]
    assert "not repo_map/entity_memory" in wire["messages"][0]["content"]
    data = {"hits": [], "retrieval": {"profile": "basic"}}
    view = observation_view({"tool": "search_code", "arguments": {}, "result": {"status": "ok", "data": data}})
    assert "not call sites or caller counts" in view["result"]["data"]["match_scope"]


def test_symbol_recovery_never_invents_missing_or_deleted_counterpart(store, investigation):
    runtime = AgentRuntime(store, investigation, ScriptedProvider([]))
    head_id = investigation["head"]["snapshot_id"]
    result = runtime.registry.invoke("get_neighbors", {"snapshot_id": head_id, "symbol_id": "f" * 64}, "absent")
    assert result.status == "error" and result.data["symbol_bindings"] == []
    outside = runtime.registry.invoke("get_neighbors", {"snapshot_id": "0" * 64, "symbol_id": "f" * 64}, "outside")
    assert outside.error_code == "invalid_snapshot" and outside.data is None
    base = store.snapshot(investigation["base"]["snapshot_id"])
    target = next(s for s in base.symbols if s.qualname == "total")
    # Simulate a deleted name in the other immutable fixture snapshot, without remapping IDs.
    head = store.snapshot(head_id)
    head.symbols = [s for s in head.symbols if s.qualname != "total"]
    original = store.snapshot
    store.snapshot = lambda sid: head if sid == head_id else original(sid)
    try:
        rejected = runtime.registry.invoke(
            "get_neighbors", {"snapshot_id": head_id, "symbol_id": target.symbol_id}, "deleted"
        )
        assert rejected.status == "error"
        lookup = rejected.data["symbol_bindings"][0]["lookup"]
        located = runtime.registry.invoke("find_symbol", lookup["arguments"], "deleted-lookup")
        assert located.status == "ok" and located.data["hits"] == []
    finally:
        store.snapshot = original


def test_retained_call_observation_preserves_candidate_indices_and_empty_scope():
    from reposcope.agent.working_context import retained_call_observation

    edges = [
        {
            "source_id": f"s{i}",
            "target_id": "t",
            "relation_type": "CALLS" if i else "CONTAINS",
            "resolution": "candidate",
        }
        for i in range(5)
    ]
    data = {
        "relations": edges,
        "neighbor_query": {"symbol_id": "t", "direction": "incoming"},
        "source_evidence": [],
        "truncated": True,
    }
    row = {
        "call_id": "c",
        "tool": "get_neighbors",
        "arguments": {},
        "result": {"status": "ok", "data": data, "artifact_id": digest(data)},
    }
    original = copy.deepcopy(row)
    compact = retained_call_observation(row)["result"]["data"]
    assert [c["edge_index"] for c in compact["call_neighbors"]] == [1, 2, 3]
    assert all(c["resolution"] == "candidate" and c["source_reference_omitted"] for c in compact["call_neighbors"])
    assert compact["call_neighbors_omitted"] == 1 and compact["query_truncated"]
    assert compact["edge_index_scope"] == "artifact.relations" and row == original
    row["result"]["data"]["relations"] = []
    empty = retained_call_observation(row)["result"]["data"]
    assert empty["call_neighbors"] == [] and "not proof" in empty["meaning"]
    row["result"]["status"] = "error"
    assert retained_call_observation(row) is None


def test_packing_retains_successful_call_observation_beside_latest_error(store, investigation):
    from reposcope.agent.working_context import prepare_context
    from reposcope.llm.investigation import conservative_tokens

    runtime = AgentRuntime(store, investigation, ScriptedProvider([]))
    runtime._plan()
    base = store.snapshot(investigation["base"]["snapshot_id"])
    total = next(s for s in base.symbols if s.qualname == "total")
    args = {"snapshot_id": base.snapshot_id, "symbol_id": total.symbol_id}
    result = runtime.registry.invoke("get_neighbors", args, "found").model_dump()
    result["data"]["unresolved"] = [{"reason": "large unrelated unresolved expression " * 1000}]
    result["artifact_id"] = runtime.journal.artifact(runtime.run_id, result["data"])
    wrong = {**args, "snapshot_id": investigation["head"]["snapshot_id"]}
    error = runtime.registry.invoke("get_neighbors", wrong, "wrong").model_dump()
    runtime.state["history"] = [
        {"call_id": "found", "tool": "get_neighbors", "arguments": args, "result": result},
        {"call_id": "wrong", "tool": "get_neighbors", "arguments": wrong, "result": error},
    ]
    original = copy.deepcopy(runtime.state["history"])
    wire, packing = prepare_context(
        runtime.report,
        runtime.state,
        runtime.context_provider,
        {"finish": AgentAnswer.model_json_schema()},
        12000,
        runtime.journal,
    )
    context = json.loads(wire["messages"][-1]["content"])
    history = context["history"]
    assert history[-1]["result"]["error_code"] == "invalid_symbol"
    retained = history[0]["result"]["data"]
    assert retained["call_neighbors"][0]["label"] == "api.py:order"
    assert retained["edge_index_scope"] == "artifact.relations"
    assert len(history) == 2 and packing["request_upper_bound"] <= 12000
    assert conservative_tokens(wire) <= 12000
    assert runtime.state["history"] == original


def test_neighbor_query_label_and_version_survive_both_projections(store, investigation):
    from reposcope.agent.working_context import observation_view, retained_call_observation

    runtime = AgentRuntime(store, investigation, ScriptedProvider([]))
    for side in ("base", "head"):
        snap = store.snapshot(investigation[side]["snapshot_id"])
        symbol = next(s for s in snap.symbols if s.qualname == "total")
        for direction in ("incoming", "outgoing"):
            args = {"snapshot_id": snap.snapshot_id, "symbol_id": symbol.symbol_id, "direction": direction}
            result = runtime.registry.invoke("get_neighbors", args, side + direction).model_dump()
            result["artifact_id"] = digest(result["data"])
            row = {"tool": "get_neighbors", "arguments": args, "result": result}
            query = result["data"]["neighbor_query"]
            assert query["label"] == "calc.py:total" and query["sides"] == [side]
            assert query["direction"] == direction
            for view in (observation_view(row), retained_call_observation(row)):
                assert view["result"]["data"]["neighbor_query"] == query
                meaning = view["result"]["data"].get(
                    "meaning", view["result"]["data"].get("relationship_summary", {}).get("meaning")
                )
                assert "symbol/version/direction" in meaning


def test_unresolved_source_excerpt_keeps_literal_target_and_graph_unchanged(store, investigation, git_repo):
    from reposcope.agent.tools import ToolExecutor, ToolRegistry
    from reposcope.agent.verifier import validate_evidence

    repo, commit, _ = git_repo
    source = "import calc\ndef indirect(x):\n    return getattr(calc, 'total')(x)\ndef multi(x):\n    return getattr(\n        calc, 'legacy'\n    )(x)\n"
    sha = commit({"dynamic.py": source})
    snap = build_snapshot(store, repo, sha)
    base = store.snapshot(investigation["base"]["snapshot_id"])
    report = analyze(store, repo, base, snap, "source-line-probe")
    registry = ToolRegistry(ToolExecutor(store, report))
    original = digest(snap.model_dump())
    for name, literal in [("indirect", "    return getattr(calc, 'total')(x)"), ("multi", "    return getattr(")]:
        symbol = next(s for s in snap.symbols if s.qualname == name)
        result = registry.invoke(
            "get_neighbors",
            {"snapshot_id": snap.snapshot_id, "symbol_id": symbol.symbol_id, "direction": "outgoing"},
            name,
        )
        assert result.status == "ok" and result.data["call_neighbors"] == []
        assert "not callers" in result.data["unresolved_scope"]
        assert "statement" in result.data["unresolved_source_scope"]
        for item in result.data["unresolved"]:
            excerpt = item["source_excerpt"]
            assert excerpt["source"] == literal and excerpt["start"] == excerpt["end"] == item["line"]
            assert validate_evidence(store, report, excerpt["evidence_id"])["source"] == literal
            assert excerpt["evidence_id"] in result.evidence_ids
    assert digest(store.snapshot(snap.snapshot_id).model_dump()) == original


def test_unresolved_projection_keeps_whole_units_and_only_displayed_citations():
    from reposcope.agent.references import ReferenceCodec
    from reposcope.agent.working_context import observation_view, retained_call_observation

    units = [
        {
            "path": "a.py",
            "line": i + 1,
            "expr": "getattr",
            "source_excerpt": {
                "evidence_id": f"e{i}",
                "snapshot_id": "snap",
                "path": "a.py",
                "start": i + 1,
                "end": i + 1,
                "source": "getattr(a, 'total')",
                "content_hash": "hash",
            },
        }
        for i in range(4)
    ]
    data = {
        "relations": [],
        "source_evidence": [],
        "neighbor_query": {
            "symbol_id": "s",
            "snapshot_id": "snap",
            "direction": "incoming",
            "label": "a.py:f",
            "sides": ["base"],
        },
        "unresolved": units,
        "unresolved_total": 4,
    }
    row = {
        "tool": "get_neighbors",
        "arguments": {},
        "result": {"status": "ok", "data": data, "artifact_id": digest(data)},
    }
    original = copy.deepcopy(row)
    projected = observation_view(row)["result"]
    assert projected["evidence_ids"] == ["e0", "e1"]
    compact = retained_call_observation(row)["result"]["data"]
    assert compact["unresolved"] == units[:2] and compact["unresolved_omitted"] == 2
    codec = ReferenceCodec()
    encoded = codec.transform(compact)
    assert codec.transform(encoded, decode=True) == compact
    assert row == original
    row["result"]["data"]["unresolved"][0]["source_excerpt"]["source"] = "x" * 3000
    compact = retained_call_observation(row)["result"]["data"]
    assert compact["unresolved"] == units[1:3] and compact["unresolved_omitted"] == 2


def test_relation_reference_rejects_noncall_wrong_index_and_missing_receipt(store, investigation):
    runtime, result, ref, payload = observed_call_fixture(store, investigation)
    bad = copy.deepcopy(payload)
    bad["claims"][0]["relation_refs"][0]["edge_index"] = 49
    with pytest.raises(RepoScopeError, match="observed CALLS"):
        validate_answer(store, investigation, bad)
    noncall = next(i for i, e in enumerate(result["data"]["relations"]) if e["relation_type"] != "CALLS")
    bad["claims"][0]["relation_refs"][0]["edge_index"] = noncall
    with pytest.raises(RepoScopeError, match="observed CALLS"):
        validate_answer(store, investigation, bad)
    with pytest.raises(RepoScopeError, match="observed CALLS"):
        validate_answer(store, {**investigation, "run_id": "another-run"}, payload)
    history = copy.deepcopy(runtime.state["history"])
    history[0]["result"]["status"] = "error"
    runtime.save(history=history)
    with pytest.raises(RepoScopeError, match="observed CALLS"):
        validate_answer(store, investigation, payload)
    missing = copy.deepcopy(payload)
    missing["claims"][0]["relation_refs"] = []
    with pytest.raises(RepoScopeError, match="require"):
        validate_answer(store, investigation, missing)


def test_relation_reference_rejects_artifact_tampering_and_query_reversal(store, investigation):
    runtime, result, ref, payload = observed_call_fixture(store, investigation)
    changed = copy.deepcopy(result["data"])
    changed["neighbor_query"]["direction"] = "outgoing"
    aid = runtime.journal.artifact(runtime.run_id, changed)
    row = copy.deepcopy(runtime.state["history"][0])
    row["result"].update(data=changed, artifact_id=aid)
    # A forged but internally hashed query must also match its receipt arguments.
    runtime.save(history=[row])
    payload["claims"][0]["relation_refs"][0]["artifact_id"] = aid
    with pytest.raises(RepoScopeError, match="observed CALLS"):
        validate_answer(store, investigation, payload)
    with store.connect() as db:
        db.execute(
            "UPDATE agent_artifacts SET data=? WHERE run_id=? AND artifact_id=?",
            (json.dumps(changed), runtime.run_id, ref["artifact_id"]),
        )
    runtime.save(history=[{"tool": "get_neighbors", "arguments": row["arguments"], "result": result}])
    payload["claims"][0]["relation_refs"] = [ref]
    with pytest.raises(RepoScopeError, match="observed CALLS"):
        validate_answer(store, investigation, payload)


def test_relation_refs_use_original_indices_after_projection_and_in_model_roundtrip(store, investigation):
    from reposcope.agent.working_context import observation_view, retained_call_observation

    runtime, result, ref, payload = observed_call_fixture(store, investigation)
    row = runtime.state["history"][0]
    for projected in (observation_view(row), retained_call_observation(row)):
        assert projected["result"]["data"]["call_neighbors"][0]["relation_ref"] == ref
    # A fresh run exercises the actual journal/codec/finish boundary, not just the validator.
    store.settings.agent_budget = {"tokens": 24000}
    run_id = store.enqueue("analysis", {"relation_roundtrip": True})
    report = copy.deepcopy(investigation)
    report["run_id"] = run_id
    store.update(run_id, "analyzing", result=report)

    def finish(wire):
        context = json.loads(wire["messages"][-1]["content"])
        named = context["history"][-1]["result"]["data"]["call_neighbors"][0]
        assert named["relation_ref"]["artifact_id"].startswith("A")
        assert context["reference_types"]["A"] == "stored result"
        value = copy.deepcopy(payload)
        value["claims"][0]["relation_refs"] = [named["relation_ref"]]
        return {"tool": "finish", "arguments": value, "summary": "Cite observed call"}

    provider = ScriptedProvider(
        [{"tool": "get_neighbors", "arguments": row["arguments"], "summary": "Read callers"}, finish]
    )
    output = AgentRuntime(store, report, provider).run()
    assert "relation_observations" in output["agent_answer"], output["metadata"]["agent"]
    assert output["agent_answer"]["relation_observations"][0]["caller"]["label"] == "api.py:order"
    assert output["metadata"]["agent"]["completion_reason"] == "model_finished"


def test_relation_reference_cannot_promote_candidate_resolution(store, investigation, git_repo):
    from pydantic import ValidationError

    repo, commit, _ = git_repo
    sha = commit({"calc.py": "def deco(f):\n    return f\n@deco\ndef total(x):\n    return x\n"})
    snapshot = build_snapshot(store, repo, sha)
    report = analyze(store, repo, snapshot, snapshot, investigation["run_id"])
    store.update(investigation["run_id"], "analyzing", result=report)
    _, _, _, payload = observed_call_fixture(store, report)
    result = validate_answer(store, report, payload)
    assert result["relation_observations"][0]["resolution"] == "candidate"
    assert result["relation_observations"][0]["sides"] == ["base", "head"]
    payload["claims"][0]["relation_refs"][0]["resolution"] = "resolved"
    with pytest.raises(ValidationError):
        validate_answer(store, report, payload)


def test_query_reference_records_empty_scope_without_proving_absence(store, investigation):
    runtime, result, ref, _ = observed_call_fixture(store, investigation)
    args = {**runtime.state["history"][0]["arguments"], "direction": "outgoing"}
    empty = runtime.registry.invoke("get_neighbors", args, "empty").model_dump()
    empty["artifact_id"] = runtime.journal.artifact(runtime.run_id, empty["data"])
    runtime.save(history=runtime.state["history"] + [{"tool": "get_neighbors", "arguments": args, "result": empty}])
    payload = {
        "summary": "Scoped query result",
        "claims": [
            {
                "claim_id": "q1",
                "kind": "query",
                "text": "This outgoing query returned zero CALLS",
                "query_refs": [{"artifact_id": empty["artifact_id"]}],
            }
        ],
    }
    answer_value = validate_answer(store, investigation, payload)
    observation = answer_value["query_observations"][0]
    assert observation["label"] == "calc.py:total" and observation["direction"] == "outgoing"
    assert observation["returned_call_counts"] == {"resolved": 0, "candidate": 0, "unknown": 0}
    assert observation["truncated"] is False and "never proof" in observation["meaning"]
    assert answer_value["query_validation"] == "passed_for_declared_references"
    with pytest.raises(RepoScopeError, match="observed neighbor"):
        validate_answer(store, {**investigation, "run_id": "another"}, payload)
    payload["claims"][0]["query_refs"] = []
    with pytest.raises(RepoScopeError, match="require"):
        validate_answer(store, investigation, payload)


def test_reference_migration_preserves_text_all_other_references_and_scope(store, investigation):
    from reposcope.agent.reference_migration import apply_migration, migration_candidate

    runtime, codec, raw = migration_fixture(store, investigation)
    original = copy.deepcopy(raw)
    moves, _, candidate = migration_candidate(store, investigation, codec.references, raw)
    patch = {"draft_hash": digest(raw), "moves": moves}
    fixed = apply_migration(store, investigation, codec.references, raw, patch)
    assert raw == original
    assert fixed["summary"] == raw["summary"] and fixed["unknowns"] == raw["unknowns"]
    assert fixed["claims"][0]["evidence_ids"] == codec.transform(raw["claims"][0], decode=True)["evidence_ids"]
    assert fixed["claims"][1]["text"] == raw["claims"][1]["text"]
    assert fixed["claims"][1]["evidence_ids"] == []
    assert fixed["claims"][1]["query_refs"] == [{"artifact_id": moves[0]["artifact_id"]}]
    assert validate_answer(store, investigation, fixed)["query_observations"][0]["label"] == "calc.py:total"
    assert candidate["claims"][1]["limitations"] == raw["claims"][1]["limitations"]


def test_reference_migration_rejects_wrong_draft_missing_moves_and_new_ids(store, investigation):
    from pydantic import ValidationError

    from reposcope.agent.reference_migration import apply_migration, migration_candidate

    _, codec, raw = migration_fixture(store, investigation)
    moves, _, _ = migration_candidate(store, investigation, codec.references, raw)
    for patch in [
        {"draft_hash": "other", "moves": moves},
        {"draft_hash": digest(raw), "moves": [{**moves[0], "index": 1}]},
        {"draft_hash": digest(raw), "moves": [{**moves[0], "artifact_id": "0" * 64}]},
        {"draft_hash": digest(raw), "moves": moves + moves},
    ]:
        with pytest.raises(RepoScopeError, match="exactly"):
            apply_migration(store, investigation, codec.references, raw, patch)
    with pytest.raises(ValidationError):
        apply_migration(
            store,
            investigation,
            codec.references,
            raw,
            {"draft_hash": digest(raw), "moves": moves, "summary": "rewritten"},
        )


def test_reference_migration_packs_small_and_rejects_over_budget(store, investigation):
    from reposcope.agent.reference_migration import prepare_migration
    from reposcope.agent.references import ReferenceProviderView

    runtime, codec, raw = migration_fixture(store, investigation)
    provider = ReferenceProviderView(ScriptedProvider([]), codec)
    wire, packing = prepare_migration(investigation, runtime.state, provider, 9000, runtime.journal)
    assert packing["reference_migration"] and packing["request_upper_bound"] < 9000
    assert wire["max_tokens"] == 512
    context = json.loads(wire["messages"][-1]["content"])
    assert context["draft_hash"] == digest(raw) and "reference_repair_draft_json" not in context
    assert context["allowed_moves"][0]["artifact_id"].startswith("A")
    with pytest.raises(RepoScopeError, match="budget"):
        prepare_migration(investigation, runtime.state, provider, 100, runtime.journal)
    for malformed in (
        {**raw, "claims": {"q1": raw["claims"][1]}},
        {**raw, "claims": ["not a claim"]},
        {**raw, "claims": [{**raw["claims"][1], "evidence_ids": {"A1": True}}]},
        {**raw, "claims": [{**raw["claims"][1], "query_refs": {"artifact_id": "A1"}}]},
    ):
        runtime.state["feedback"]["reference_repair_draft_json"] = json.dumps(malformed)
        assert prepare_migration(investigation, runtime.state, provider, 9000, runtime.journal) is None
    # An artifact from a different tool cannot be silently moved to query_refs.
    aid = runtime.journal.artifact(runtime.run_id, {"unrelated": "source result"})
    invalid = copy.deepcopy(raw)
    invalid["claims"][1]["evidence_ids"] = [codec.transform({"artifact_id": aid})["artifact_id"]]
    runtime.state["references"] = codec.references
    runtime.state["feedback"]["reference_repair_draft_json"] = json.dumps(invalid)
    assert prepare_migration(investigation, runtime.state, provider, 9000, runtime.journal) is None


def test_reference_migration_real_runtime_once_and_settled_receipt_resume(store, investigation):
    store.settings.agent_budget = {"tokens": 24000}
    snap = store.snapshot(investigation["base"]["snapshot_id"])
    total = next(s for s in snap.symbols if s.qualname == "total")

    def malformed(wire):
        context = json.loads(wire["messages"][-1]["content"])
        artifact = context["history"][-1]["result"]["artifact_id"]
        return {
            "tool": "finish",
            "summary": "Malformed query citation",
            "arguments": {
                "summary": "Observed callers",
                "claims": [
                    {
                        "claim_id": "q1",
                        "text": "Only callers returned by this query are known",
                        "status": "unknown",
                        "evidence_ids": [artifact],
                    }
                ],
                "unknowns": ["Runtime callers not established"],
            },
        }

    def migrate(wire):
        context = json.loads(wire["messages"][-1]["content"])
        assert context["reference_migration"] is True
        return {
            "tool": "finish",
            "summary": "Move query citation",
            "arguments": {
                "draft_hash": context["draft_hash"],
                "moves": [
                    {k: v for k, v in m.items() if k in {"claim_id", "index", "artifact_id"}}
                    for m in context["allowed_moves"]
                ],
            },
        }

    provider = ScriptedProvider(
        [
            {
                "tool": "get_neighbors",
                "arguments": {"snapshot_id": snap.snapshot_id, "symbol_id": total.symbol_id},
                "summary": "Read callers",
            },
            malformed,
            migrate,
        ]
    )
    result = AgentRuntime(store, investigation, provider).run()
    assert result["metadata"]["agent"]["completion_reason"] == "model_finished"
    assert len(provider.calls) == 3
    assert result["agent_answer"]["claims"][0]["text"] == "Only callers returned by this query are known"
    assert result["agent_answer"]["query_observations"][0]["label"] == "calc.py:total"
    runtime = AgentRuntime(store, result, ScriptedProvider([]))
    replay = runtime.run()
    assert replay["agent_answer"] == result["agent_answer"]
    actions = [a for a in runtime.journal.actions(runtime.run_id) if a["kind"] == "model"]
    assert len(actions) == 3 and sum(bool(a["request"]["packing"].get("reference_migration")) for a in actions) == 1
    assert any(
        a["result"].get("error_code") == "invalid_reference_type" and a["result"].get("wire_decision") for a in actions
    )
    # The migration response can also be lost; its reservation must not be resent.
    run_id = store.enqueue("analysis", {"migration_unknown_probe": True})
    fresh = copy.deepcopy(investigation)
    fresh["run_id"] = run_id
    store.update(run_id, "analyzing", result=fresh)
    interrupted = ScriptedProvider(
        [
            {
                "tool": "get_neighbors",
                "arguments": {"snapshot_id": snap.snapshot_id, "symbol_id": total.symbol_id},
                "summary": "Read callers",
            },
            malformed,
            migrate,
        ]
    )

    def fault(point):
        if point == "after_model_before_receipt" and len(interrupted.calls) == 3:
            raise KeyboardInterrupt()

    with pytest.raises(KeyboardInterrupt):
        AgentRuntime(store, fresh, interrupted, fault=fault).run()
    resumed_provider = ScriptedProvider([])
    stopped = AgentRuntime(store, fresh, resumed_provider).run()
    assert stopped["metadata"]["agent"]["phase"] == "needs_attention"
    assert stopped["metadata"]["agent"]["usage"]["unknown_usage"] == 1
    assert len(resumed_provider.calls) == 0


def test_invalid_migration_response_is_settled_and_preserved(store, investigation):
    runtime, codec, _ = migration_fixture(store, investigation)
    runtime.save(phase="investigate")
    provider = ScriptedProvider(
        [{"tool": "finish", "summary": "Invalid patch", "arguments": {"draft_hash": "wrong", "moves": []}}]
    )
    # The saved model identity is the same scripted fixture; inspect a real reserved/settled action.
    result = AgentRuntime(store, investigation, provider).run()
    assert result["metadata"]["agent"]["completion_reason"] == "invalid_reference_migration"
    assert result["metadata"]["agent"]["usage"]["unknown_usage"] == 0
    assert len(provider.calls) == 1
    actions = [a for a in runtime.journal.actions(runtime.run_id) if a["kind"] == "model"]
    assert len(actions) == 1 and actions[0]["status"] == "failed"
    receipt = actions[0]["result"]
    assert receipt["wire_decision"]["arguments"]["moves"] == []
    assert receipt["error_code"] == "invalid_reference_migration"
