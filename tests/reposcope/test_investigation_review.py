import copy
import json

import pytest
from _agent_support import ScriptedProvider, answer, observed_call_fixture, reviewed_answer

from reposcope.agent.runtime import AgentRuntime
from reposcope.agent.verifier import validate_answer
from reposcope.analysis.impact import analyze
from reposcope.config import RepoScopeError
from reposcope.indexing.parser import build_snapshot
from reposcope.llm.investigation import wire_request
from reposcope.models import digest


@pytest.mark.parametrize("backend", ["durable", "langgraph"])
def test_semantic_review_is_budgeted_and_never_formal_validation(store, investigation, backend):
    if backend == "langgraph":
        pytest.importorskip("langgraph")
    store.settings.agent_features = {"planning": False, "semantic_review": True}
    provider = ScriptedProvider([answer(investigation), reviewed_answer])
    result = AgentRuntime(store, investigation, provider, backend=backend).run()
    audit = result["metadata"]["agent"]["semantic_review"]
    assert audit["status"] == "completed" and audit["changed"]
    assert audit["formal_scoring_allowed"] is False and audit["independent"] is False
    assert result["agent_answer"]["semantic_validation"] == "not_independently_reviewed"
    assert result["metadata"]["agent"]["usage"]["decisions"] == 2
    assert result["metadata"]["agent"]["usage"]["charged_tokens"] == 300
    # The original candidate and its hash survive independently of the revision.
    draft = result["tool_calls"][-1]["result"]["data"]
    assert digest(draft) == audit["draft_hash"]
    assert draft["summary"] == answer(investigation)["arguments"]["summary"]


@pytest.mark.parametrize(
    "fault_point,expected",
    [("after_review_receipt", "completed"), ("after_review_model_before_receipt", "response_unknown")],
)
def test_semantic_review_recovery_never_dispatches_twice(store, investigation, fault_point, expected):
    store.settings.agent_features = {"planning": False, "semantic_review": True}

    def fault(point):
        if point == fault_point:
            raise KeyboardInterrupt()

    provider = ScriptedProvider([answer(investigation), reviewed_answer])
    with pytest.raises(KeyboardInterrupt):
        AgentRuntime(store, investigation, provider, fault=fault).run()
    assert len(provider.calls) == 2
    resumed = ScriptedProvider([])
    result = AgentRuntime(store, investigation, resumed).run()
    assert not resumed.calls
    assert result["metadata"]["agent"]["semantic_review"]["status"] == expected
    if expected == "response_unknown":
        assert result["metadata"]["agent"]["phase"] == "needs_attention"
        assert result["agent_answer"]["summary"] == answer(investigation)["arguments"]["summary"]


@pytest.mark.parametrize("error", ["invalid_evidence", "model_request_failed"])
def test_failed_semantic_review_preserves_original_without_retry(store, investigation, error):
    store.settings.agent_features = {"planning": False, "semantic_review": True}
    revised = answer(investigation)
    revised["arguments"]["claims"][0]["evidence_ids"] = ["0" * 64]
    provider = ScriptedProvider(
        [answer(investigation), RepoScopeError(error, "failed") if error == "model_request_failed" else revised]
    )
    result = AgentRuntime(store, investigation, provider).run()
    audit = result["metadata"]["agent"]["semantic_review"]
    assert audit["status"] == "failed"
    assert len(provider.calls) == 2
    assert result["agent_answer"]["summary"] == answer(investigation)["arguments"]["summary"]


def test_review_decision_budget_is_not_extended(store, investigation):
    store.settings.agent_features = {"planning": False, "semantic_review": True}
    store.settings.agent_budget = {"decisions": 1}
    provider = ScriptedProvider([answer(investigation)])
    result = AgentRuntime(store, investigation, provider).run()
    assert len(provider.calls) == 1
    assert result["metadata"]["agent"]["semantic_review"] == {
        **result["metadata"]["agent"]["semantic_review"],
        "status": "skipped",
        "reason": "decision_budget",
    }


def test_review_cannot_cite_valid_but_unsupplied_source(store, investigation, monkeypatch):
    from reposcope.agent import semantic_review

    store.settings.agent_features = {"planning": False, "semantic_review": True}
    prepare = semantic_review.prepare_review

    def without_evidence(*args):
        wire, packing = prepare(*args)
        packing["supplied_evidence_ids"] = []
        return wire, packing

    monkeypatch.setattr(semantic_review, "prepare_review", without_evidence)
    result = AgentRuntime(store, investigation, ScriptedProvider([answer(investigation), reviewed_answer])).run()
    assert result["metadata"]["agent"]["semantic_review"]["reason"] == "source_coverage_blocks_revision"
    assert result["agent_answer"]["summary"] == answer(investigation)["arguments"]["summary"]


def test_review_token_budget_skips_without_dispatch_or_erasing_draft(store, investigation):
    store.settings.agent_features = {"planning": False, "semantic_review": True}
    provider = ScriptedProvider([answer(investigation)])
    from reposcope.llm.investigation import conservative_tokens

    provider.request_bound = lambda wire: (
        100000
        if '"semantic_review":"source-review-v4.1-fact-catalog"' in wire["messages"][-1]["content"]
        else conservative_tokens(wire)
    )
    result = AgentRuntime(store, investigation, provider).run()
    assert len(provider.calls) == 1
    assert result["metadata"]["agent"]["semantic_review"]["reason"] == "review_budget"
    assert result["agent_answer"]["summary"] == answer(investigation)["arguments"]["summary"]


def test_review_records_merge_only_same_snapshot_and_preserve_reference_bodies(store, investigation):
    from reposcope.agent.review_evidence import ReviewSources

    pool = ReviewSources(store, investigation)
    all_sources = {}
    for side in ("base", "head"):
        snap = store.snapshot(investigation[side]["snapshot_id"])
        for path, start, end in [("calc.py", 1, 2), ("calc.py", 2, 2), ("api.py", 1, 3)]:
            source = "\n".join(snap.files[path].splitlines()[start - 1 : end])
            value = {
                "snapshot_id": snap.snapshot_id,
                "path": path,
                "start": start,
                "end": end,
                "source": source,
                "content_hash": digest(source),
            }
            eid = digest(value)
            store.put("evidence", eid, value)
            all_sources[eid] = copy.deepcopy(value)
            pool.add(eid)
    records = pool.records()
    assert len(records) == 4  # Two versions, two paths; overlapping calc views share one body.
    assert sum(len(r["evidence_views"]) for r in records) == 6
    for r in records:
        for view in r["evidence_views"]:
            original = all_sources[view["evidence_id"]]
            assert (
                "\n".join(r["source"].split("\n")[view["start"] - r["start"] : view["end"] - r["start"] + 1])
                == original["source"]
            )
            assert store.get("evidence", view["evidence_id"]) == original
    assert len({r["source"] for r in records if r["path"] == "calc.py"}) == 2


def test_review_supplements_preserve_unchanged_import_after_deletion(store, git_repo):
    from reposcope.agent.review_evidence import ReviewSources

    repo, commit, _ = git_repo
    base_sha = commit(
        {
            "calc.py": "def legacy(x):\n    return x\n",
            "api.py": "from calc import legacy\n\ndef call(x):\n    return legacy(x)\n",
        }
    )
    head_sha = commit({"calc.py": "# deleted legacy\n"})
    base, head = (build_snapshot(store, repo, sha) for sha in (base_sha, head_sha))
    report = analyze(store, repo, base, head, "source-review-test")
    caller = next(s for s in base.symbols if s.path == "api.py" and s.qualname == "call")
    eid = store.evidence(base, caller)
    pool = ReviewSources(store, report)
    for group in pool.supplement_groups([eid]):
        for item in group:
            pool.add(item)
    records = [r for r in pool.records() if r["path"] == "api.py"]
    assert {r["snapshot_id"] for r in records} == {base.snapshot_id, head.snapshot_id}
    assert all("from calc import legacy" in r["source"] for r in records)
    assert not any(s.qualname == "legacy" for s in head.symbols)
    # Reading a residual import must not create a new resolved Head relationship.
    assert store.snapshot(head.snapshot_id).relations == head.relations


def test_review_wire_keeps_assertions_but_withholds_unread_reference_handles(store, investigation, monkeypatch):
    from reposcope.agent.review_evidence import ReviewSources
    from reposcope.agent.semantic_review import prepare_review

    runtime = AgentRuntime(store, investigation, ScriptedProvider([]))
    runtime.state["answer"] = validate_answer(store, investigation, answer(investigation)["arguments"])
    original = copy.deepcopy(runtime.state["answer"])
    # A failed read admission must not turn an ID in the candidate into inspected evidence.
    original_add = ReviewSources.add
    absent = original["claims"][0]["evidence_ids"][0]
    monkeypatch.setattr(ReviewSources, "add", lambda self, eid: None if eid == absent else original_add(self, eid))
    wire, packing = prepare_review(runtime, 12000)
    context = json.loads(wire["messages"][-1]["content"])
    assert context["draft"]["claims"][0]["text"] == original["claims"][0]["text"]
    assert context["draft"]["claims"][0]["unread_reference_count"] == 1
    assert context["draft"]["claims"][0]["evidence_ids"] == []
    assert absent not in packing["supplied_evidence_ids"]
    assert runtime.state["answer"] == original


@pytest.mark.parametrize(
    "violation,code",
    [
        ("wrong_side", "review_wrong_side"),
        ("false_quote", "review_invalid_quote"),
        ("partial_quote", "review_invalid_quote"),
        ("lost_head", "review_version_loss"),
        ("missing_claim", "review_target_mismatch"),
        ("duplicate_claim", "review_target_mismatch"),
        ("partial_patch", "review_incomplete_patch"),
    ],
)
def test_fact_patch_rejects_unbound_or_incomplete_rewrites(store, investigation, violation, code):
    from reposcope.agent.review_patch import apply_review_patch

    base = store.snapshot(investigation["base"]["snapshot_id"])
    head = store.snapshot(investigation["head"]["snapshot_id"])
    ids = [store.evidence(snap, next(s for s in snap.symbols if s.qualname == "total")) for snap in (base, head)]
    draft = answer(investigation)["arguments"]
    draft["claims"][0]["evidence_ids"] = ids
    draft = validate_answer(store, investigation, draft)
    original = copy.deepcopy(draft)
    facts = [
        {"side": side, "evidence_id": eid, "quote": quote}
        for side, eid, quote in zip(("base", "head"), ids, ("return x", "return x + 1"), strict=True)
    ]
    payload = {
        "checks": [
            {"claim_id": None, "facts": copy.deepcopy(facts), "decision": "keep"},
            {
                "claim_id": "c1",
                "facts": copy.deepcopy(facts),
                "decision": "replace",
                "replacement": "Changed return expression.",
            },
        ]
    }
    if violation == "wrong_side":
        payload["checks"][1]["facts"][0]["side"] = "head"
    if violation == "false_quote":
        payload["checks"][1]["facts"][1]["quote"] = "return x + 999"
    if violation == "partial_quote":
        payload["checks"][1]["facts"][1]["quote"] = "return x"
    if violation == "lost_head":
        payload["checks"][1]["facts"] = payload["checks"][1]["facts"][:1]
    if violation == "missing_claim":
        payload["checks"].pop()
    if violation == "duplicate_claim":
        payload["checks"].append(copy.deepcopy(payload["checks"][-1]))
    if violation == "partial_patch":
        payload["checks"][0] = {"claim_id": None, "facts": [], "decision": "unreviewed"}
    with pytest.raises(RepoScopeError) as exc:
        apply_review_patch(store, investigation, draft, payload, {"supplied_evidence_ids": ids})
    assert exc.value.code == code
    assert draft == original


def test_fact_patch_preserves_original_support_unknowns_and_claim_set(store, investigation):
    from reposcope.agent.review_patch import apply_review_patch

    draft = validate_answer(store, investigation, answer(investigation)["arguments"])
    eid = draft["claims"][0]["evidence_ids"][0]
    side = next(
        s for s in ("base", "head") if investigation[s]["snapshot_id"] == store.get("evidence", eid)["snapshot_id"]
    )
    facts = [{"side": side, "evidence_id": eid, "quote": "return x"}]
    payload = {
        "checks": [
            {"claim_id": None, "facts": facts, "decision": "keep"},
            {"claim_id": "c1", "facts": facts, "decision": "replace", "replacement": "total has a return expression."},
        ]
    }
    result, checks = apply_review_patch(store, investigation, draft, payload, {"supplied_evidence_ids": [eid]})
    assert result["claims"][0]["evidence_ids"] == draft["claims"][0]["evidence_ids"]
    assert result["claims"][0]["status"] == draft["claims"][0]["status"]
    assert result["unknowns"] == draft["unknowns"] and result["summary"] == draft["summary"]
    assert result["semantic_validation"] == "not_independently_reviewed"
    assert [c["claim_id"] for c in result["claims"]] == ["c1"]
    assert checks[1]["facts"][0]["quote_hash"] == digest("return x")


def test_unreviewed_patch_is_explicit_noop_and_cannot_modify_fields(store, investigation):
    from reposcope.agent.review_patch import apply_review_patch

    draft = validate_answer(store, investigation, answer(investigation)["arguments"])
    payload = {"checks": [{"claim_id": None, "decision": "unreviewed"}, {"claim_id": "c1", "decision": "unreviewed"}]}
    result, checks = apply_review_patch(store, investigation, draft, payload, {"supplied_evidence_ids": []})
    assert result == draft and all(c["decision"] == "unreviewed" for c in checks)
    payload["checks"][0]["replacement"] = "silently rewritten"
    with pytest.raises(RepoScopeError, match="unreviewed"):
        apply_review_patch(store, investigation, draft, payload, {"supplied_evidence_ids": []})


def test_source_free_unknown_can_be_retained_without_fake_source_fact(store, investigation):
    from reposcope.agent.review_patch import apply_review_patch

    value = answer(investigation)["arguments"]
    value["claims"].append({"claim_id": "c2", "text": "No test result is available.", "status": "unknown"})
    draft = validate_answer(store, investigation, value)
    eid = draft["claims"][0]["evidence_ids"][0]
    side = next(
        s for s in ("base", "head") if store.get("evidence", eid)["snapshot_id"] == investigation[s]["snapshot_id"]
    )
    facts = [{"side": side, "evidence_id": eid, "quote": "return x"}]
    payload = {
        "checks": [
            {"claim_id": None, "facts": facts, "decision": "keep"},
            {
                "claim_id": "c1",
                "facts": facts,
                "decision": "replace",
                "replacement": "total contains a return expression.",
            },
            {"claim_id": "c2", "facts": [], "decision": "keep"},
        ]
    }
    result, checks = apply_review_patch(store, investigation, draft, payload, {"supplied_evidence_ids": [eid]})
    assert result["claims"][1] == draft["claims"][1]
    assert checks[-1]["source_review"].startswith("not_applicable")


def test_review_schema_binds_exact_targets_without_cross_request_leakage(store, investigation):
    from reposcope.agent.semantic_review import prepare_review

    provider = ScriptedProvider([])
    prepared = []

    def capture(context, schemas, history, output):
        prepared.append(copy.deepcopy(schemas["finish"]))
        return wire_request(context, schemas, history, "json", output)

    provider.prepare = capture
    runtime = AgentRuntime(store, investigation, provider)
    runtime.state["answer"] = validate_answer(store, investigation, answer(investigation)["arguments"])
    wire, _ = prepare_review(runtime, 12000)
    first = prepared[-1]
    context = json.loads(wire["messages"][-1]["content"])
    assert context["review_target_ids"] == [None, "c1"]
    assert first["properties"]["checks"]["minItems"] == first["properties"]["checks"]["maxItems"] == 2
    assert first["$defs"]["ReviewCatalogCheck"]["properties"]["claim_id"]["enum"] == [None, "c1"]
    assert "claim_id" in first["$defs"]["ReviewCatalogCheck"]["required"]
    runtime.state["answer"]["claims"].append(
        {"claim_id": "summary", "text": "Unknown detail", "status": "unknown", "evidence_ids": []}
    )
    prepare_review(runtime, 12000)
    second = prepared[-1]
    assert second["properties"]["checks"]["minItems"] == 3
    assert second["$defs"]["ReviewCatalogCheck"]["properties"]["claim_id"]["enum"] == [None, "c1", "summary"]
    assert first["$defs"]["ReviewCatalogCheck"]["properties"]["claim_id"]["enum"] == [None, "c1"]


def test_review_readiness_summary_uses_all_original_support_and_counterevidence(store, investigation):
    from reposcope.agent.review_patch import review_readiness, review_requirements

    draft = validate_answer(store, investigation, answer(investigation)["arguments"])
    head = store.snapshot(investigation["head"]["snapshot_id"])
    hid = store.evidence(head, next(s for s in head.symbols if s.qualname == "total"))
    bid = draft["claims"][0]["evidence_ids"][0]
    draft["claims"][0]["counterevidence_ids"] = [hid]
    draft["claims"].append(
        {"claim_id": "source-free", "text": "Tests not run", "status": "unknown", "evidence_ids": []}
    )
    requirements = review_requirements(store, investigation, draft)
    rows = review_readiness(requirements, {bid})
    assert rows[0]["claim_id"] is None and rows[0]["missing_sources"] == 1
    assert rows[0]["required_sides"] == ["base", "head"]
    assert rows[0]["allowed_decisions"] == rows[1]["allowed_decisions"] == ["unreviewed"]
    assert rows[2]["keep_requires_facts"] is False
    assert rows[2]["allowed_decisions"] == ["keep", "unreviewed"]
    complete = review_readiness(requirements, {bid, hid})
    assert all(r["allowed_decisions"] == ["keep", "replace", "unreviewed"] for r in complete)
    assert all(r["missing_sources"] == 0 for r in complete)
    assert rows[0]["missing_sources"] == 1  # Earlier projection remains unchanged.


def test_review_wire_reports_omitted_original_ids_and_server_ignores_forged_readiness(
    store, investigation, monkeypatch
):
    from reposcope.agent.review_evidence import ReviewSources
    from reposcope.agent.review_patch import apply_review_patch, review_readiness, review_requirements
    from reposcope.agent.semantic_review import prepare_review

    runtime = AgentRuntime(store, investigation, ScriptedProvider([]))
    runtime.state["answer"] = validate_answer(store, investigation, answer(investigation)["arguments"])
    draft = copy.deepcopy(runtime.state["answer"])
    absent = draft["claims"][0]["evidence_ids"][0]
    original_add = ReviewSources.add
    monkeypatch.setattr(ReviewSources, "add", lambda self, eid: None if eid == absent else original_add(self, eid))
    wire, packing = prepare_review(runtime, 12000)
    context = json.loads(wire["messages"][-1]["content"])
    expected = review_readiness(review_requirements(store, investigation, draft), packing["supplied_evidence_ids"])
    assert context["review_targets"] == packing["review_targets"] == expected
    assert context["draft"]["claims"][0]["evidence_ids"] == []
    assert expected[0]["missing_sources"] == expected[1]["missing_sources"] == 1
    assert expected[0]["allowed_decisions"] == ["unreviewed"]
    payload = {
        "checks": [
            {"claim_id": None, "decision": "keep", "facts": []},
            {"claim_id": "c1", "decision": "keep", "facts": []},
        ]
    }
    packing["review_targets"] = [
        {"claim_id": None, "allowed_decisions": ["keep"]},
        {"claim_id": "c1", "allowed_decisions": ["keep"]},
    ]
    with pytest.raises(RepoScopeError) as exc:
        apply_review_patch(store, investigation, draft, payload, packing)
    assert exc.value.code == "review_incomplete_target"
    assert draft == runtime.state["answer"]


def test_review_readiness_does_not_treat_unknown_unbound_summary_as_source_checked():
    from reposcope.agent.review_patch import review_readiness

    requirements = [
        {"claim_id": None, "evidence_ids": [], "required_sides": [], "keep_requires_facts": True},
        {"claim_id": "c1", "evidence_ids": [], "required_sides": [], "keep_requires_facts": False},
    ]
    rows = review_readiness(requirements, set())
    assert rows[0]["allowed_decisions"] == ["unreviewed"]
    assert rows[1]["allowed_decisions"] == ["keep", "unreviewed"]


def test_review_gate_skips_without_reserving_model_and_is_stable_on_resume(store, investigation, monkeypatch):
    from reposcope.agent import semantic_review

    store.settings.agent_features = {"planning": False, "semantic_review": True}
    prepare = semantic_review.prepare_review

    def missing_source(*args):
        wire, packing = prepare(*args)
        packing["supplied_evidence_ids"] = []
        return wire, packing

    monkeypatch.setattr(semantic_review, "prepare_review", missing_source)
    provider = ScriptedProvider([answer(investigation)])
    runtime = AgentRuntime(store, investigation, provider)
    result = runtime.run()
    audit = result["metadata"]["agent"]["semantic_review"]
    assert audit["status"] == "skipped" and audit["reason"] == "source_coverage_blocks_revision"
    assert len(provider.calls) == 1 and runtime.journal.action(audit["action_id"]) is None
    assert result["metadata"]["agent"]["usage"]["decisions"] == 1
    assert result["metadata"]["agent"]["usage"]["charged_tokens"] == 150
    assert result["agent_answer"]["summary"] == answer(investigation)["arguments"]["summary"]
    assert runtime.journal.read_artifact(runtime.run_id, audit["prepared_wire_artifact_id"])
    assert any(t["allowed_decisions"] == ["unreviewed"] for t in audit["review_targets"])
    restored = AgentRuntime(store, investigation, ScriptedProvider([])).run()
    assert restored["agent_answer"] == result["agent_answer"]
    assert restored["metadata"]["agent"]["semantic_review"] == audit


def test_relation_reference_binds_observed_edge_and_survives_review(store, investigation):
    from reposcope.agent.review_patch import apply_review_patch, review_requirements

    runtime, result, ref, payload = observed_call_fixture(store, investigation)
    answer_value = validate_answer(store, investigation, payload)
    row = answer_value["relation_observations"][0]
    assert row["caller"]["label"] == "api.py:order" and row["callee"]["label"] == "calc.py:total"
    assert row["snapshot_id"] == investigation["base"]["snapshot_id"] and row["direction"] == "incoming"
    assert row["resolution"] == "resolved" and row["edge_index"] == ref["edge_index"]
    assert answer_value["relation_validation"] == "passed_for_declared_references"
    assert answer_value["semantic_validation"] == "not_independently_reviewed"
    assert review_requirements(store, investigation, answer_value)
    patch = {
        "checks": [
            {"claim_id": None, "decision": "unreviewed", "facts": []},
            {"claim_id": "c1", "decision": "keep", "facts": []},
        ]
    }
    revised, _ = apply_review_patch(store, investigation, answer_value, patch, {"supplied_evidence_ids": []})
    assert revised["relation_observations"] == answer_value["relation_observations"]


def test_range_review_reconstructs_long_complete_lines_without_model_quote(store, investigation, git_repo):
    from reposcope.agent.review_patch import apply_review_patch

    repo, commit, _ = git_repo
    value = "x" * 300
    sha = commit({"calc.py": f'def total(x):\n    return "{value}"\n'})
    snap = build_snapshot(store, repo, sha)
    report = analyze(store, repo, snap, snap, investigation["run_id"])
    eid = store.evidence(snap, next(s for s in snap.symbols if s.qualname == "total"))
    draft = validate_answer(
        store,
        report,
        {"summary": "Long literal", "claims": [{"claim_id": "c1", "text": "Long literal", "evidence_ids": [eid]}]},
    )
    facts = [{"side": side, "evidence_id": eid, "start": 2, "end": 2} for side in ("base", "head")]
    patch = {"checks": [{"claim_id": cid, "decision": "keep", "facts": facts} for cid in (None, "c1")]}
    final, checks = apply_review_patch(
        store, report, draft, patch, {"fact_format": "line_range", "supplied_evidence_ids": [eid]}
    )
    assert final == draft
    assert checks[0]["facts"][0]["quote_hash"] == digest(f'    return "{value}"')
    assert checks[0]["facts"][0]["fact_format"] == "line_range"
    # The legacy quote protocol still rejects a >240 character copied quote.
    for check in patch["checks"]:
        check["facts"] = [{"side": "base", "evidence_id": eid, "quote": f'    return "{value}"'}]
    with pytest.raises(ValueError):
        apply_review_patch(store, report, draft, patch, {"supplied_evidence_ids": [eid]})


@pytest.mark.parametrize("case", ["outside_view", "reversed", "wrong_side", "unseen", "copied_quote"])
def test_range_review_rejects_unbound_or_mixed_facts(store, investigation, case):
    from pydantic import ValidationError

    from reposcope.agent.review_patch import apply_review_patch

    draft = validate_answer(store, investigation, answer(investigation)["arguments"])
    eid = draft["claims"][0]["evidence_ids"][0]
    ev = store.get("evidence", eid)
    side = next(s for s in ("base", "head") if ev["snapshot_id"] == investigation[s]["snapshot_id"])
    fact = {"side": side, "evidence_id": eid, "start": ev["start"], "end": ev["end"]}
    allowed = [eid]
    if case == "outside_view":
        fact["end"] = ev["end"] + 1
    if case == "reversed":
        fact.update(start=ev["end"], end=ev["start"])
    if case == "wrong_side":
        fact["side"] = "head" if side == "base" else "base"
    if case == "unseen":
        allowed = []
    if case == "copied_quote":
        fact["quote"] = "return x"
    patch = {"checks": [{"claim_id": cid, "decision": "keep", "facts": [fact]} for cid in (None, "c1")]}
    with pytest.raises((RepoScopeError, ValidationError)):
        apply_review_patch(
            store, investigation, draft, patch, {"fact_format": "line_range", "supplied_evidence_ids": allowed}
        )


def test_review_wire_numbers_lines_and_preserves_allowed_views(store, investigation):
    from reposcope.agent.semantic_review import prepare_review

    runtime = AgentRuntime(store, investigation, ScriptedProvider([]))
    runtime.state["answer"] = validate_answer(store, investigation, answer(investigation)["arguments"])
    wire, packing = prepare_review(runtime, 12000)
    context = runtime.reference_codec.transform(json.loads(wire["messages"][-1]["content"]), decode=True)
    assert packing["fact_format"] == "catalog"
    for record in context["source_records"]:
        assert "source" not in record
        lines = record["numbered_source"].split("\n")
        decoded = []
        for i, line in enumerate(lines):
            prefix, text = line.split(": ", 1)
            assert int(prefix) == record["start"] + i
            decoded.append(text)
        for view in record["evidence_views"]:
            ev = store.get("evidence", view["evidence_id"])
            assert (
                "\n".join(decoded[view["start"] - record["start"] : view["end"] - record["start"] + 1]) == ev["source"]
            )


@pytest.mark.parametrize("case", ["too_many_lines", "too_many_bytes", "blank"])
def test_range_fact_size_limits_preserve_atomic_original(store, investigation, git_repo, case):
    from reposcope.agent.review_patch import apply_review_patch

    repo, commit, _ = git_repo
    code = "def total(x):\n" + "".join("    pass\n" for _ in range(14)) + "    return x\n"
    if case == "too_many_bytes":
        code = 'def total(x):\n    return "' + ("字" * 800) + '"\n'
    if case == "blank":
        code = "def total(x):\n\n    return x\n"
    sha = commit({"calc.py": code})
    snap = build_snapshot(store, repo, sha)
    report = analyze(store, repo, snap, snap, investigation["run_id"])
    eid = store.evidence(snap, next(s for s in snap.symbols if s.qualname == "total"))
    draft = validate_answer(
        store,
        report,
        {"summary": "Original", "claims": [{"claim_id": "c1", "text": "Original", "evidence_ids": [eid]}]},
    )
    original = copy.deepcopy(draft)
    start, end = (1, 14) if case == "too_many_lines" else (2, 2)
    facts = [{"side": side, "evidence_id": eid, "start": start, "end": end} for side in ("base", "head")]
    payload = {
        "checks": [
            {"claim_id": cid, "decision": "replace", "facts": facts, "replacement": "Cannot be applied"}
            for cid in (None, "c1")
        ]
    }
    with pytest.raises(RepoScopeError, match="Fact|Selected fact"):
        apply_review_patch(store, report, draft, payload, {"fact_format": "line_range", "supplied_evidence_ids": [eid]})
    assert draft == original


def test_catalog_facts_are_complete_bounded_source_not_model_ranges(store, investigation):
    from reposcope.agent.review_evidence import ReviewSources
    from reposcope.agent.review_patch import apply_review_patch, fact_catalog

    draft = validate_answer(store, investigation, answer(investigation)["arguments"])
    pool = ReviewSources(store, investigation)
    for side in ("base", "head"):
        snap = store.snapshot(investigation[side]["snapshot_id"])
        pool.add(store.evidence(snap, next(s for s in snap.symbols if s.qualname == "total")))
    catalog = fact_catalog(pool.records(), investigation)
    assert {f["side"] for f in catalog} == {"base", "head"}
    for fact in catalog:
        value = store.get("evidence", fact["evidence_id"])
        assert value["start"] <= fact["start"] <= fact["end"] <= value["end"]
        assert fact["end"] - fact["start"] < 12
    payload = {
        "checks": [
            {"claim_id": cid, "decision": "keep", "facts": [{"fact_id": f["fact_id"]} for f in catalog]}
            for cid in (None, "c1")
        ]
    }
    packing = {"fact_format": "catalog", "fact_catalog": catalog, "supplied_evidence_ids": list(pool.values)}
    final, checks = apply_review_patch(store, investigation, draft, payload, packing)
    assert final == draft and all(c["facts"] for c in checks)
    payload["checks"][0]["facts"][0]["fact_id"] = "F999"
    with pytest.raises(RepoScopeError, match="offered"):
        apply_review_patch(store, investigation, draft, payload, packing)
    payload["checks"][0]["facts"][0] = {"fact_id": catalog[0]["fact_id"], "start": 1}
    with pytest.raises(ValueError):
        apply_review_patch(store, investigation, draft, payload, packing)


def test_catalog_bounds_long_views_and_unselectable_sources_gate_revision():
    from reposcope.agent.review_patch import fact_catalog, review_readiness

    lines = ["line " + str(i) for i in range(30)] + ["字" * 800]
    record = {
        "snapshot_id": "s",
        "path": "x.py",
        "start": 10,
        "source": "\n".join(lines),
        "evidence_views": [{"evidence_id": "e", "start": 10, "end": 40}],
    }
    catalog = fact_catalog([record], {"base": {"snapshot_id": "s"}, "head": {"snapshot_id": "t"}})
    assert [(f["start"], f["end"]) for f in catalog] == [(10, 21), (22, 33), (34, 39)]
    req = [{"claim_id": None, "evidence_ids": ["e"], "required_sides": ["base", "head"], "keep_requires_facts": True}]
    ready = review_readiness(req, {"e"}, {f["side"] for f in catalog})
    assert ready[0]["allowed_decisions"] == ["unreviewed"]
