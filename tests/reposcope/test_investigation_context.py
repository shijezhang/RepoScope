import copy
import json

import pytest
from _agent_support import ScriptedProvider, answer

from reposcope.agent.contracts import AgentAnswer
from reposcope.agent.runtime import AgentRuntime
from reposcope.analysis.impact import analyze
from reposcope.indexing.parser import build_snapshot
from reposcope.models import digest


def test_new_graph_facts_count_as_progress_even_when_source_is_already_known(store, investigation):
    runtime = AgentRuntime(store, investigation, ScriptedProvider([]))
    snapshot = store.snapshot(investigation["head"]["snapshot_id"])
    target = next(symbol for symbol in snapshot.symbols if symbol.qualname == "total")
    result = runtime.registry.invoke(
        "get_neighbors", {"snapshot_id": snapshot.snapshot_id, "symbol_id": target.symbol_id}, "graph-read"
    )
    assert result.status == "ok" and result.data["relations"]
    runtime.save(phase="assess", latest=result.model_dump(), evidence_seen=result.evidence_ids, no_progress=1)
    runtime.step()
    assert runtime.state["no_progress"] == 0
    assert runtime.state["graph_facts_seen"]
    runtime.save(phase="assess")
    runtime.step()
    assert runtime.state["no_progress"] == 1


def test_partial_query_results_are_not_confused_with_offloaded_payloads(store, investigation):
    from reposcope.agent.contracts import AgentAnswer
    from reposcope.agent.working_context import prepare_context

    runtime = AgentRuntime(store, investigation, ScriptedProvider([]))
    runtime.state["history"] = [
        {
            "call_id": "partial",
            "tool": "get_neighbors",
            "arguments": {},
            "summary": "Bounded graph",
            "result": {
                "status": "ok",
                "data": {"relations": [], "truncated": True},
                "truncated": True,
                "payload_offloaded": False,
                "artifact_id": "a" * 64,
                "evidence_ids": [],
            },
        }
    ]
    wire, _ = prepare_context(
        investigation,
        runtime.state,
        runtime.provider,
        {"finish": AgentAnswer.model_json_schema()},
        24000,
        runtime.journal,
    )
    context = json.loads(wire["messages"][-1]["content"])
    assert context["history"][0]["result"]["data"]["truncated"] is True


def test_mutable_test_plan_cache_is_bound_to_report_revision(store, investigation):
    run_id, plan_id = investigation["run_id"], investigation["test_plan"]["plan_id"]
    candidates = {"tool": "get_test_candidates", "arguments": {"run_id": run_id}, "summary": "Read plan"}
    validate = {"tool": "run_tests", "arguments": {"run_id": run_id, "plan_id": plan_id}, "summary": "Validate"}

    def execute():
        report = copy.deepcopy(investigation)
        report["revision"] += 1
        report["test_plan"].update(status="completed", nodeids=["test_x"])
        report["executions"] = [
            {
                "kind": "comparison",
                "execution_id": run_id,
                "comparison": {"comparable": True, "tests": [{"finding": "passed_both"}]},
            }
        ]
        store.update(run_id, "analyzing", result=report)

    result = AgentRuntime(
        store,
        investigation,
        ScriptedProvider([candidates, validate, candidates, answer(investigation)]),
        execute,
        allow_tests=True,
    ).run()
    plans = [row for row in result["tool_calls"] if row["tool"] == "get_test_candidates"]
    assert len(plans) == 2
    assert plans[0]["result"]["data"]["collection_required"] is True
    assert plans[1]["result"]["status"] == "ok"
    assert plans[1]["result"]["data"]["status"] == "completed"


def test_graph_tools_expose_dynamic_unknowns_without_inventing_edges(store, investigation, git_repo):
    from reposcope.agent.tools import ToolExecutor, ToolRegistry

    repo, commit, _ = git_repo
    head_sha = commit({"dynamic.py": "import calc\ndef indirect(x):\n    return getattr(calc, 'total')(x)\n"})
    head = build_snapshot(store, repo, head_sha)
    base = store.snapshot(investigation["base"]["snapshot_id"])
    report = analyze(store, repo, base, head, "dynamic-tools", question="Inspect dynamic dispatch")
    symbol = next(symbol for symbol in head.symbols if symbol.qualname == "indirect")
    registry = ToolRegistry(ToolExecutor(store, report, provider=object()))
    result = registry.invoke(
        "get_neighbors",
        {"snapshot_id": head.snapshot_id, "symbol_id": symbol.symbol_id, "direction": "outgoing"},
        "dynamic-read",
    )
    assert result.status == "ok"
    assert result.data["unresolved_total"] > 0
    assert not result.data["relations"]
    assert result.evidence_ids


@pytest.mark.parametrize("backend", ["durable", "langgraph"])
def test_default_planning_creates_a_model_plan_before_investigation(store, investigation, backend):
    from reposcope.agent.planner import initial_plan

    if backend == "langgraph":
        pytest.importorskip("langgraph")
    store.settings.agent_features = {}
    provider = ScriptedProvider(
        [
            {"tool": "update_plan", "arguments": initial_plan(investigation), "summary": "Plan investigation"},
            answer(investigation),
        ]
    )
    result = AgentRuntime(store, investigation, provider, backend=backend).run()
    assert [row["tool"] for row in result["tool_calls"]] == ["update_plan", "finish"]
    assert result["metadata"]["agent"]["plan"]["hypotheses"]
    assert provider.calls[0]["_response_kind"] == "plan"


def test_diff_pairs_reach_final_context_and_latest_observation_is_retained(store, investigation):
    from reposcope.agent.working_context import prepare_context

    runtime = AgentRuntime(store, investigation, ScriptedProvider([]))
    runtime.state["history"] = [
        {
            "call_id": "latest",
            "tool": "get_neighbors",
            "arguments": {},
            "summary": "Keep this observation",
            "result": {"status": "ok", "data": {"relations": [], "marker": "latest-observation"}, "evidence_ids": []},
        }
    ]
    wire, packing = prepare_context(
        investigation,
        runtime.state,
        runtime.provider,
        {"finish": AgentAnswer.model_json_schema()},
        12000,
        runtime.journal,
    )
    context = json.loads(wire["messages"][-1]["content"])
    assert context["history"][0]["result"]["data"]["marker"] == "latest-observation"
    (pair,) = context["changed_hunks"]
    assert "return x\n" in pair["base"]["source"] + "\n"
    assert "return x + 1" in pair["head"]["source"]
    assert pair["base"]["snapshot_id"] != pair["head"]["snapshot_id"]
    assert packing["request_upper_bound"] <= 12000
    assert packing["omitted_change_hunks"] == 0


@pytest.mark.parametrize("schema_overhead", [0, 10000])
def test_change_evidence_survives_history_and_large_schema_floor(store, investigation, schema_overhead):
    from reposcope.agent.working_context import prepare_context
    from reposcope.llm.investigation import conservative_tokens

    class HeavyProvider(ScriptedProvider):
        @staticmethod
        def request_bound(wire):
            return conservative_tokens(wire) + schema_overhead

    runtime = AgentRuntime(store, investigation, HeavyProvider([]))
    runtime.state["history"] = [
        {
            "call_id": str(i),
            "tool": "get_neighbors",
            "arguments": {},
            "summary": "Graph observation",
            "result": {
                "status": "ok",
                "data": {"marker": str(i), "payload": "observed graph facts " * 90},
                "evidence_ids": [],
            },
        }
        for i in range(5)
    ]
    wire, packing = prepare_context(
        investigation,
        runtime.state,
        runtime.provider,
        {"finish": AgentAnswer.model_json_schema()},
        24000,
        runtime.journal,
    )
    context = json.loads(wire["messages"][-1]["content"])
    assert len(context["changed_hunks"]) == 1
    assert context["history"][-1]["result"]["data"]["marker"] == "4"
    assert packing["request_upper_bound"] <= 24000
    assert packing["omitted_results"] > 0


@pytest.mark.parametrize("answer_bound, expected_tool", [(7500, "finish"), (5000, "update_plan")])
def test_answer_headroom_can_preempt_replanning_above_fixed_threshold(
    store, investigation, monkeypatch, answer_bound, expected_tool
):
    from reposcope.agent.planner import initial_plan

    store.settings.agent_budget = {"tokens": 20000}
    action = (
        answer(investigation)
        if expected_tool == "finish"
        else {"tool": "update_plan", "arguments": initial_plan(investigation), "summary": "Revise fixture plan"}
    )
    provider = ScriptedProvider([action])
    runtime = AgentRuntime(store, investigation, provider)
    runtime.state["replan_pending"] = True
    usage = {**runtime.usage(), "charged_tokens": 9000, "decisions": 2}
    monkeypatch.setattr(runtime, "usage", lambda: usage)
    offered = []

    def prepare(report, state, wrapped, schemas, remaining, journal):
        offered.append(set(schemas))
        assert remaining == 11000  # Above the old fixed 9000 threshold.
        wire = wrapped.prepare({"planning_stage": "revision"}, schemas, [], 1200)
        return wire, {"request_upper_bound": answer_bound}

    monkeypatch.setattr("reposcope.agent.runtime.prepare_context", prepare)
    runtime._investigate()
    assert offered[-1] == {expected_tool}
    assert runtime.state["pending"]["tool"] == expected_tool
    assert runtime.state["packing"][-1]["headroom_finalization"] == (expected_tool == "finish")


def test_omitted_changes_can_be_read_as_scoped_artifacts(store, investigation, git_repo):
    from reposcope.agent.working_context import prepare_context

    repo, commit, _ = git_repo
    before = ("\n" * 14).join(f"def item_{i}(x):\n    return x\n" for i in range(6))
    base_sha = commit({"many.py": before})
    head_sha = commit({"many.py": before.replace("return x", "return x + 1")})
    base, head = (build_snapshot(store, repo, sha) for sha in (base_sha, head_sha))
    rid = store.enqueue("analysis", {"repo_id": repo["repo_id"], "base": base_sha, "head": head_sha})
    investigation = analyze(store, repo, base, head, rid)
    store.update(rid, "analyzing", result=investigation)
    runtime = AgentRuntime(store, investigation, ScriptedProvider([]))
    schemas = runtime.schemas()
    assert "read_result" in schemas  # Available before any tool history exists.
    wire, packing = prepare_context(
        investigation, runtime.state, runtime.context_provider, schemas, 24000, runtime.journal
    )
    context = json.loads(wire["messages"][-1]["content"])
    assert context["change_catalog"]
    catalog = runtime.reference_codec.transform(context["change_catalog"][0], decode=True)
    result = runtime._invoke("read_result", {"artifact_id": catalog["artifact_id"]}, "read-window", 10)
    assert result.status == "ok"
    assert result.data["change_window"]["hunk_index"] == catalog["hunk_index"]
    assert result.data["change_window"]["base"]["snapshot_id"] == investigation["base"]["snapshot_id"]
    assert result.data["change_window"]["head"]["snapshot_id"] == investigation["head"]["snapshot_id"]
    assert packing["request_upper_bound"] <= 24000


def test_large_graph_observation_keeps_complete_records_and_explicit_omissions():
    from reposcope.agent.working_context import observation_view

    edges = [{"source_id": f"s{i}", "target_id": "target", "resolution": "candidate"} for i in range(30)]
    data = {
        "relations": edges,
        "truncated": True,
        "unresolved": [{"path": "x.py", "line": i} for i in range(20)],
        "unresolved_total": 100,
        "source_evidence": [{"symbol_id": f"s{i}", "evidence_id": f"e{i}"} for i in range(30)],
    }
    row = {
        "tool": "get_neighbors",
        "arguments": {"symbol_id": "target"},
        "result": {
            "data": data,
            "status": "ok",
            "evidence_ids": [f"e{i}" for i in range(30)],
            "artifact_id": "a" * 64,
            "payload_offloaded": True,
            "truncated": True,
        },
    }
    view = observation_view(row)
    projected = view["result"]["data"]
    assert projected["relations"] == edges[:3]
    assert projected["relations_omitted_from_context"] == 27
    assert projected["unresolved_total"] == 100
    assert projected["unresolved_omitted_from_context"] == 18
    assert projected["evidence_ids"] == ["e0", "e1", "e2"]
    assert projected["truncated"] is True
    assert view["result"]["context_projection"] is True
    assert len(row["result"]["data"]["relations"]) == 30


def test_graph_projection_does_not_cut_a_path_into_a_false_connection():
    from reposcope.agent.working_context import observation_view

    path = [{"source_id": str(i), "target_id": str(i + 1)} for i in range(8)]
    row = {
        "tool": "find_paths",
        "arguments": {"source_id": "0", "target_id": "8"},
        "result": {
            "status": "ok",
            "data": {"paths": [path, path], "truncated": False, "expanded": 25, "source_evidence": []},
            "evidence_ids": [],
        },
    }
    data = observation_view(row)["result"]["data"]
    assert data["paths"] == [path]
    assert data["paths_omitted_from_context"] == 1
    assert data["truncated"] is False  # Query truncation differs from prompt omission.


def test_oversized_latest_source_is_an_explicit_unread_pointer_not_a_budget_dead_end(store, investigation):
    from reposcope.agent.working_context import prepare_context

    runtime = AgentRuntime(store, investigation, ScriptedProvider([]))
    eid = next(row["evidence_id"] for row in investigation["impacts"] if row["distance"] > 0)
    # Synthetic large receipt isolates prompt admission; hash validation is tested separately.
    source = {**store.get("evidence", eid), "source": "large source line\n" * 1500}
    artifact_id = runtime.journal.artifact(investigation["run_id"], source)
    runtime.state["history"] = [
        {
            "call_id": "large",
            "tool": "read_evidence",
            "arguments": {"evidence_id": eid},
            "summary": "Read whole unit",
            "result": {
                "status": "ok",
                "data": source,
                "evidence_ids": [eid],
                "artifact_id": artifact_id,
                "payload_offloaded": False,
            },
        }
    ]
    wire, packing = prepare_context(
        investigation,
        runtime.state,
        runtime.context_provider,
        {"finish": AgentAnswer.model_json_schema()},
        12000,
        runtime.journal,
    )
    context = json.loads(wire["messages"][-1]["content"])
    result = context["history"][-1]["result"]
    assert result["source_body_omitted"] is True
    assert "source" not in result["data"]
    assert "not inspected" in result["meaning"]
    assert context["changed_hunks"]  # Existing actual diff evidence remains available.
    assert packing["request_upper_bound"] <= 12000
    assert runtime.state["history"][0]["result"]["data"]["source"] == source["source"]
    assert runtime.journal.read_artifact(investigation["run_id"], artifact_id)["source"] == source["source"]


def test_large_paired_window_delivers_two_unread_source_pointers(store, investigation):
    from reposcope.agent.working_context import prepare_context

    runtime = AgentRuntime(store, investigation, ScriptedProvider([]))
    sources = [
        {**store.get("evidence", row["evidence_id"]), "source": "large source\n" * 1200}
        for row in investigation["impacts"][:2]
    ]
    data = {"run_id": investigation["run_id"], "change_window": {"base": sources[0], "head": sources[1]}}
    aid = runtime.journal.artifact(investigation["run_id"], data)
    runtime.state["history"] = [
        {
            "call_id": "pair",
            "tool": "read_result",
            "arguments": {"artifact_id": aid},
            "result": {"status": "ok", "data": data, "artifact_id": aid, "evidence_ids": []},
        }
    ]
    wire, packing = prepare_context(
        investigation,
        runtime.state,
        runtime.context_provider,
        {"finish": AgentAnswer.model_json_schema()},
        12000,
        runtime.journal,
    )
    result = json.loads(wire["messages"][-1]["content"])["history"][-1]["result"]
    assert result["omitted_source_bodies"] == 2
    assert result["data"]["change_window"]["base"]["source_body_omitted"] is True
    assert "source" not in result["data"]["change_window"]["head"]
    assert runtime.journal.read_artifact(investigation["run_id"], aid) == data
    assert packing["request_upper_bound"] <= 12000


def test_large_non_source_artifact_is_an_explicit_receipt_not_a_silent_drop(store, investigation):
    from reposcope.agent.working_context import prepare_context

    runtime = AgentRuntime(store, investigation, ScriptedProvider([]))
    data = {"large_payload": ["opaque text " * 10000]}
    aid = runtime.journal.artifact(investigation["run_id"], data)
    runtime.state["history"] = [
        {
            "call_id": "opaque",
            "tool": "read_result",
            "arguments": {"artifact_id": aid},
            "result": {"status": "ok", "data": data, "artifact_id": aid, "evidence_ids": []},
        }
    ]
    wire, packing = prepare_context(
        investigation,
        runtime.state,
        runtime.context_provider,
        {"finish": AgentAnswer.model_json_schema()},
        12000,
        runtime.journal,
    )
    result = json.loads(wire["messages"][-1]["content"])["history"][-1]["result"]
    assert result["payload_not_in_prompt"] is True
    assert "data" not in result
    assert result["status"] == "ok"
    assert runtime.journal.read_artifact(investigation["run_id"], aid) == data
    assert packing["pointer_only_results"] == 1


def test_graph_projection_prioritizes_calls_and_recounts_only_displayed_edges():
    from reposcope.agent.working_context import observation_view

    edges = [
        {"source_id": f"s{i}", "target_id": "target", "relation_type": kind, "resolution": resolution}
        for i, (kind, resolution) in enumerate(
            [
                ("CONTAINS", "resolved"),
                ("IMPORTS", "resolved"),
                ("INHERITS", "resolved"),
                ("CALLS", "candidate"),
                ("CALLS", "resolved"),
            ]
        )
    ]
    data = {
        "relations": edges,
        "truncated": False,
        "neighbor_query": {"symbol_id": "target", "direction": "incoming"},
        "source_evidence": [
            {"symbol_id": sid, "evidence_id": "e-" + sid} for sid in ["target", *[e["source_id"] for e in edges]]
        ],
        "relationship_summary": {"call_counts": {"resolved": 99}},
    }
    original = copy.deepcopy(data)
    row = {
        "tool": "get_neighbors",
        "arguments": {"symbol_id": "target"},
        "result": {"status": "ok", "data": data, "artifact_id": "artifact"},
    }
    projected = observation_view(row)["result"]["data"]
    assert [e["relation_type"] for e in projected["relations"]] == ["CALLS", "CALLS", "CONTAINS"]
    summary = projected["relationship_summary"]
    assert summary["call_counts"] == {"resolved": 1, "candidate": 1, "unknown": 0}
    assert summary["non_call_counts"] == {"CONTAINS": 1}
    assert summary["scope"] == "displayed_static_edges" and summary["edges_omitted"]
    assert data == original and len(data["relations"]) == 5


@pytest.mark.parametrize("owner_kind", ["function", "method", "async_method"])
def test_context_prioritizes_syntax_fix_over_named_comment_and_exposes_consumer(store, git_repo, owner_kind):
    import textwrap

    from reposcope.agent.change_evidence import change_windows

    repo, commit, _ = git_repo

    def source(files):
        if owner_kind == "function":
            return files
        return {
            path: "class Subject:\n"
            + textwrap.indent(text.replace("def ", "async def ") if owner_kind == "async_method" else text, "    ")
            for path, text in files.items()
        }

    original = {"a.py": "def iter_text(x):\n    return x\n", "z.py": "def decode(content):\n    return [content]\n"}
    b = commit(source(original))
    h = commit(
        source(
            {
                "a.py": "def iter_text(x):\n    return x  # pragma: no cover\n",
                "z.py": "def decode(content):\n    return [content] if content else []\n",
            }
        )
    )
    store.put("repositories", repo["repo_id"], repo)
    base, head = (build_snapshot(store, repo, sha) for sha in (b, h))
    report = analyze(store, repo, base, head, "syntax-priority", question="Fix iter_text empty strings")
    pairs = list(change_windows(store, report))
    assert pairs[0]["path"] == "z.py"
    if owner_kind != "function":
        assert next(s for s in head.symbols if s.qualname == "Subject.decode").kind == "Method"
    assert any(p["path"] == "a.py" for p in pairs)  # Reordered, never dropped.
    unchanged = digest(head.model_dump())
    body = [
        "def boundary(x, minimum):",
        "    outside = x <= minimum",
        *["    x = x" for _ in range(9)],
        "    if outside:",
        '        raise ValueError("outside")',
        "    return x",
    ]
    b = commit(source({"limit.py": "\n".join(body) + "\n"}))
    h = commit(source({"limit.py": "\n".join(body).replace("x <= minimum", "x < minimum") + "\n"}))
    base2, head2 = (build_snapshot(store, repo, sha) for sha in (b, h))
    r = analyze(store, repo, base2, head2, "consumer-window")
    window = next(p for p in change_windows(store, r) if p["path"] == "limit.py")
    assert "raise ValueError" in window["base"]["source"] and "raise ValueError" in window["head"]["source"]
    assert window["head"]["complete_owner"] == ("boundary" if owner_kind == "function" else "Subject.boundary")
    assert digest(store.snapshot(head.snapshot_id).model_dump()) == unchanged


def test_changed_keyword_context_includes_actual_constructor_in_large_owner(store, git_repo):
    from reposcope.agent.change_evidence import change_windows

    repo, commit, _ = git_repo
    lines = [
        "def build(proxy):",
        *["    pass" for _ in range(65)],
        "    return Client(",
        *[f"        value{i}={i}," for i in range(15)],
        "        ssl_context=proxy.context,",
        "    )",
    ]
    b = commit({"transport.py": "\n".join(lines) + "\n"})
    h = commit(
        {
            "transport.py": "\n".join(lines).replace("ssl_context=proxy.context,", "proxy_ssl_context=proxy.context,")
            + "\n"
        }
    )
    store.put("repositories", repo["repo_id"], repo)
    base, head = (build_snapshot(store, repo, sha) for sha in (b, h))
    report = analyze(store, repo, base, head, "constructor-window")
    pair = next(change_windows(store, report))
    for side in ("base", "head"):
        assert "return Client(" in pair[side]["source"]
        assert "complete_owner" not in pair[side]
        assert pair[side]["complete_statement"]["start"] == 67


def test_expanded_context_falls_back_to_original_window_without_losing_change(store, git_repo):
    from reposcope.agent.change_evidence import bounded_window, change_windows
    from reposcope.agent.working_context import prepare_context

    repo, commit, _ = git_repo
    body = (
        "def check(x):\n    invalid = x < 0\n"
        + "".join("    x = x\n" for _ in range(20))
        + "    if invalid:\n        raise ValueError()\n    return x\n"
    )
    b = commit({"a.py": body})
    h = commit({"a.py": body.replace("x < 0", "x <= 0")})
    store.put("repositories", repo["repo_id"], repo)
    base, head = (build_snapshot(store, repo, sha) for sha in (b, h))
    jid = store.enqueue("analysis", {"test": "bounded-expansion"})
    report = analyze(store, repo, base, head, jid)
    store.update(jid, "analyzing", result=report)
    pair = next(change_windows(store, report))
    small = bounded_window(store, report, pair)
    assert len(small["head"]["source"]) < len(pair["head"]["source"])
    assert "x <= 0" in small["head"]["source"] and "complete_owner" not in small["head"]
    provider = ScriptedProvider([])
    from reposcope.llm.investigation import conservative_tokens

    def bound(wire):
        context = json.loads(wire["messages"][-1]["content"])
        return (
            100000
            if any("complete_owner" in p.get("head", {}) for p in context.get("changed_hunks", []))
            else conservative_tokens(wire)
        )

    provider.request_bound = bound
    runtime = AgentRuntime(store, report, provider)
    runtime._plan()
    wire, packing = prepare_context(
        report,
        runtime.state,
        runtime.context_provider,
        {"finish": AgentAnswer.model_json_schema()},
        24000,
        runtime.journal,
    )
    context = json.loads(wire["messages"][-1]["content"])
    assert "x <= 0" in context["changed_hunks"][0]["head"]["source"]
    assert packing["omitted_change_hunks"] == 0
