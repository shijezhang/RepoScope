"""Read-only binding audit; this does not judge natural-language truth."""

import argparse
import ast
import hashlib
import json
import sqlite3
import subprocess
from collections import Counter
from pathlib import Path

from reposcope.agent.contracts import QueryReference, RelationReference
from reposcope.agent.references import ReferenceCodec
from reposcope.agent.relation_context import call_neighbors, neighbor_summary
from reposcope.agent.relation_references import query_observation, relation_observation
from reposcope.agent.review_patch import apply_review_patch, review_readiness, review_requirements
from reposcope.agent.runtime import implementation_hash
from reposcope.agent.working_context import retained_call_observation
from reposcope.models import Snapshot, digest

ROOT = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--root", type=Path, required=True)
parser.add_argument("--protocol", type=Path, required=True)
parser.add_argument("--frozen-source", type=Path, help="Original package tree, only to verify a format-only difference")
args = parser.parse_args()
OUT = args.root.resolve()


def read(path):
    return json.loads(Path(path).read_text())


protocol = read(args.protocol)
auditor_hash = implementation_hash()
code_equivalence = None
if auditor_hash != protocol["implementation_hash"]:
    assert args.frozen_source is not None, "Code changed: provide and independently check the original source tree"
    frozen = {str(p.relative_to(args.frozen_source)): p.read_bytes() for p in args.frozen_source.rglob("*.py")}
    live_root = ROOT / "src/reposcope"
    live = {str(p.relative_to(live_root)): p.read_bytes() for p in live_root.rglob("*.py")}
    assert (
        digest({name: hashlib.sha256(value).hexdigest() for name, value in frozen.items()})
        == protocol["implementation_hash"]
    )
    assert set(live) == set(frozen)
    changed = []
    for name, value in live.items():
        assert ast.dump(ast.parse(value, type_comments=True)) == ast.dump(ast.parse(frozen[name], type_comments=True))
        if value != frozen[name]:
            changed.append(name)
    code_equivalence = {"all_python_ast_equal": True, "changed_files": sorted(changed), "files_checked": len(live)}
rows, bindings, citations, shards = [], [], [], []
request_traces, patch_checks = [], []
source_cache = {}
source_line_checks = []
relation_checks = []
query_checks = []
review_views = []
dataset = read(OUT / "final-result.json")
records = []
for shard in dataset["source_shards"]:
    path = ROOT / shard["artifact"]
    data = read(path)
    tasks = {t["task_id"]: t for t in data["tasks"]}
    records.extend((path, data, p, tasks[p["task_id"]]) for p in data["predictions"])
for path, data, prediction, task in records:
    assert data["implementation_hash"] == protocol["implementation_hash"]
    r = prediction["report"]
    assert digest(r) == prediction["report_hash"]
    with sqlite3.connect(
        (path.parent / prediction["task_id"] / "reposcope.sqlite3").resolve().as_uri() + "?mode=ro", uri=True
    ) as db:
        state = json.loads(
            db.execute("SELECT data FROM agent_runs WHERE run_id=?", (prediction["run_id"],)).fetchone()[0]
        )
        assert state["manifest"]["implementation_hash"] == protocol["implementation_hash"]
        assert state["budget"]["tokens"] == 24000 and state["budget"]["decisions"] == 8
        assert state["features"]["semantic_review"] is True and state["execution_policy"] == "read_only"
        assert (
            db.execute(
                "SELECT COUNT(*) FROM agent_actions WHERE run_id=? AND kind='validation'", (prediction["run_id"],)
            ).fetchone()[0]
            == 0
        )
        handles = state["references"]

        def decode(obj):
            return ReferenceCodec(handles).transform(obj, decode=True)

        def get(table, key):
            assert table in {"snapshots", "evidence"}
            return json.loads(db.execute(f"SELECT data FROM {table} WHERE id=?", (key,)).fetchone()[0])

        snapshots = {
            r[s]["snapshot_id"]: Snapshot.model_validate(get("snapshots", r[s]["snapshot_id"]))
            for s in ("base", "head")
        }

        def check_graph(v, scope, artifact_id=None):
            if v.get("edge_index_scope") == "artifact.relations":
                raw = json.loads(
                    db.execute(
                        "SELECT data FROM agent_artifacts WHERE run_id=? AND artifact_id=?",
                        (prediction["run_id"], artifact_id),
                    ).fetchone()[0]
                )
                assert digest(raw) == artifact_id
                row = {"tool": "get_neighbors", "result": {"status": "ok", "data": raw, "artifact_id": artifact_id}}
                expected = retained_call_observation(row)["result"]["data"]
                assert expected == v
                check_graph(raw, "returned")
                bindings.append(
                    {
                        "task_id": task["task_id"],
                        "scope": "retained",
                        "query": v["neighbor_query"],
                        "call_neighbors": v["call_neighbors"],
                        "artifact_id": artifact_id,
                        "edges_omitted": v["query_truncated"] or v["call_neighbors_omitted"] > 0,
                    }
                )
                return
            q, edges = v["neighbor_query"], v["relations"]
            snap = snapshots[q["snapshot_id"]]
            symbol = next(s for s in snap.symbols if s.symbol_id == q["symbol_id"])
            assert q["label"] == symbol.path + ":" + (symbol.qualname or "<module>")
            assert q["sides"] == [side for side in ("base", "head") if r[side]["snapshot_id"] == q["snapshot_id"]]
            for diagnostic in v.get("unresolved", []):
                original = {
                    k: value for k, value in diagnostic.items() if k not in {"source_excerpt", "source_body_omitted"}
                }
                assert original in snap.unresolved
                if "source_excerpt" not in diagnostic:
                    assert diagnostic["source_body_omitted"]
                    continue
                excerpt = diagnostic["source_excerpt"]
                ev = get("evidence", excerpt["evidence_id"])
                assert digest(ev) == excerpt["evidence_id"]
                assert ev == {k: value for k, value in excerpt.items() if k != "evidence_id"}
                assert ev["snapshot_id"] == snap.snapshot_id and ev["path"] == diagnostic["path"]
                assert ev["start"] == ev["end"] == diagnostic["line"]
                assert snap.files[ev["path"]].splitlines()[ev["start"] - 1] == ev["source"]
                assert digest(ev["source"]) == ev["content_hash"]
                side = next(side for side in ("base", "head") if r[side]["snapshot_id"] == snap.snapshot_id)
                key = (task["repository"], task[side + "_sha"], ev["path"])
                if key not in source_cache:
                    source_cache[key] = subprocess.check_output(
                        ["git", "-C", str(ROOT / key[0]), "show", key[1] + ":" + key[2]], text=True
                    )
                assert source_cache[key].splitlines()[ev["start"] - 1] == ev["source"]
                source_line_checks.append(
                    {
                        "task_id": task["task_id"],
                        "scope": scope,
                        "evidence_id": excerpt["evidence_id"],
                        "expr": diagnostic.get("expr"),
                        "path": ev["path"],
                        "line": ev["start"],
                        "source": ev["source"],
                    }
                )
            known = {digest(e.model_dump()) for e in snap.relations}
            assert all(digest(e) in known for e in edges)
            for ref in v["source_evidence"]:
                ev = get("evidence", ref["evidence_id"])
                assert digest(ev) == ref["evidence_id"] and ev["snapshot_id"] == q["snapshot_id"]
                sym = next(s for s in snap.symbols if s.symbol_id == ref["symbol_id"])
                assert (sym.path, sym.qualname) == (ref["path"], ref["qualname"])
            expected = call_neighbors(edges, q, v["source_evidence"])
            if scope == "displayed":
                raw = json.loads(
                    db.execute(
                        "SELECT data FROM agent_artifacts WHERE run_id=? AND artifact_id=?",
                        (prediction["run_id"], artifact_id),
                    ).fetchone()[0]
                )
                assert digest(raw) == artifact_id
                indices = {digest(edge): i for i, edge in enumerate(raw["relations"])}
                for neighbor in expected:
                    neighbor["relation_ref"] = {
                        "artifact_id": artifact_id,
                        "edge_index": indices[digest(edges[neighbor["edge_index"]])],
                    }
            assert expected == v["call_neighbors"]
            omitted = v.get("truncated", False) or v.get("relations_omitted_from_context", 0) > 0
            assert v["relationship_summary"] == neighbor_summary(
                edges, q["direction"], scope=scope + "_static_edges", edges_omitted=omitted
            )
            bindings.append(
                {
                    "task_id": task["task_id"],
                    "scope": scope,
                    "query": q,
                    "call_neighbors": expected,
                    "edges_omitted": omitted,
                }
            )

        for call in r["tool_calls"]:
            v = call.get("result", {}).get("data")
            if call["result"]["status"] == "ok" and isinstance(v, dict) and v.get("neighbor_query"):
                check_graph(v, "returned")
        error_bindings = []
        for call in r["tool_calls"]:
            if call["result"].get("error_code") != "invalid_symbol":
                continue
            v = call["result"]["data"]
            assert call["result"]["status"] == "error" and v["snapshot_id"] == call["arguments"]["snapshot_id"]
            for binding in v["symbol_bindings"]:
                snap = snapshots[binding["snapshot_id"]]
                sym = next(s for s in snap.symbols if s.symbol_id == binding["symbol_id"])
                assert (sym.path, sym.qualname) == (binding["path"], binding["qualname"])
                assert call["arguments"][binding["field"]] == sym.symbol_id
                assert binding["lookup"] == {
                    "tool": "find_symbol",
                    "arguments": {"snapshot_id": v["snapshot_id"], "query": sym.qualname or sym.path},
                }
            error_bindings.append(v)
        review_actions, review_tokens, model_calls = 0, 0, 0
        for req, response, charged in db.execute(
            "SELECT request,result,charged_tokens FROM agent_actions WHERE run_id=? AND kind='model' ORDER BY created",
            (prediction["run_id"],),
        ):
            req = json.loads(req)
            model_calls += 1
            response = json.loads(response) if response else {}
            if req.get("purpose") == protocol["review_version"]:
                review_actions += 1
                review_tokens += charged
            wire_id = req["wire_artifact_id"]
            wire = json.loads(
                db.execute(
                    "SELECT data FROM agent_artifacts WHERE run_id=? AND artifact_id=?", (prediction["run_id"], wire_id)
                ).fetchone()[0]
            )
            assert digest(wire) == wire_id
            c = decode(json.loads(wire["messages"][-1]["content"]))
            for record in c.get("source_records", []):
                for view in record["evidence_views"]:
                    ev = get("evidence", view["evidence_id"])
                    assert (
                        digest(ev) == view["evidence_id"]
                        and ev["snapshot_id"] == record["snapshot_id"]
                        and ev["path"] == record["path"]
                    )
                    assert (ev["start"], ev["end"]) == (view["start"], view["end"])
                    assert (ev["start"], ev["end"]) == (view["start"], view["end"])
                    source = "\n".join(
                        [line.split(": ", 1)[1] for line in record["numbered_source"].split("\n")][
                            view["start"] - record["start"] : view["end"] - record["start"] + 1
                        ]
                    )
                    assert source == ev["source"] and digest(source) == ev["content_hash"]
                    review_views.append(
                        {"task_id": task["task_id"], "wire_artifact_id": wire_id, "evidence_id": view["evidence_id"]}
                    )

            request_traces.append(
                {
                    "task_id": task["task_id"],
                    "wire_artifact_id": wire_id,
                    "purpose": req.get("purpose"),
                    "decision_tool": response.get("decision", {}).get("tool"),
                    "history": [
                        {
                            "tool": h["tool"],
                            "status": h["result"]["status"],
                            "call_neighbors": h["result"].get("data", {}).get("call_neighbors")
                            if isinstance(h["result"].get("data"), dict)
                            else None,
                        }
                        for h in c.get("history", [])
                    ],
                    "omitted_results": c.get("omitted_results", []),
                }
            )
            for h in c.get("history", []):
                v = h.get("result", {}).get("data")
                if isinstance(v, dict) and v.get("neighbor_query"):
                    check_graph(v, "displayed", h["result"].get("artifact_id"))
        stages = [("final", r.get("agent_answer"))]
        draft = [
            x["result"]["data"] for x in r["tool_calls"] if x["tool"] == "finish" and x["result"]["status"] == "ok"
        ]
        if draft:
            stages.append(("draft", draft[-1]))

        class PatchStore:
            def connect(self):
                return db

            def get(self, table, key):
                return get(table, key)

            def snapshot(self, sid):
                return snapshots[sid]

        for req, response in db.execute(
            "SELECT request,result FROM agent_actions WHERE run_id=? AND kind='model'", (prediction["run_id"],)
        ):
            req, response = json.loads(req), json.loads(response) if response else {}
            if req.get("purpose") != protocol["review_version"]:
                continue
            if "decision" not in response:
                patch_checks.append(
                    {
                        "task_id": task["task_id"],
                        "accepted": False,
                        "error": response.get("error_code", "unknown response; no patch to validate"),
                    }
                )
                continue
            try:
                revised, checks = apply_review_patch(
                    PatchStore(), r, draft[-1], response["decision"]["arguments"], req["packing"]
                )
            except Exception as exc:
                assert r["metadata"]["agent"]["semantic_review"]["status"] == "failed"
                patch_checks.append({"task_id": task["task_id"], "accepted": False, "error": str(exc)})
            else:
                assert revised == r["agent_answer"] and checks == r["metadata"]["agent"]["semantic_review"]["checks"]
                patch_checks.append({"task_id": task["task_id"], "accepted": True, "changed": revised != draft[-1]})
        for stage, ans in stages:
            if not ans:
                continue
            ids = {
                eid
                for claim in ans["claims"]
                for f in ("evidence_ids", "counterevidence_ids")
                for eid in claim.get(f, [])
            }
            for eid in ids:
                ev = get("evidence", eid)
                assert digest(ev) == eid
                side = next(s for s in ("base", "head") if ev["snapshot_id"] == r[s]["snapshot_id"])
                sha = task[side + "_sha"]
                key = (task["repository"], sha, ev["path"])
                if key not in source_cache:
                    source_cache[key] = subprocess.check_output(
                        ["git", "-C", str(ROOT / key[0]), "show", sha + ":" + ev["path"]], text=True
                    )
                text = "\n".join(source_cache[key].splitlines()[ev["start"] - 1 : ev["end"]])
                assert text == ev["source"] and digest(text) == ev["content_hash"]
                citations.append(
                    {
                        "task_id": task["task_id"],
                        "stage": stage,
                        "evidence_id": eid,
                        "side": side,
                        "path": ev["path"],
                        "start": ev["start"],
                        "end": ev["end"],
                    }
                )
        if draft and r.get("agent_answer"):
            expected_relations = []
            for claim in r["agent_answer"]["claims"]:
                for ref in claim.get("relation_refs", []):
                    obs = {
                        "claim_id": claim["claim_id"],
                        **relation_observation(PatchStore(), r, RelationReference.model_validate(ref)),
                    }
                    expected_relations.append(obs)
                    relation_checks.append({"task_id": task["task_id"], **obs})
            expected_queries = []
            for claim in r["agent_answer"]["claims"]:
                for ref in claim.get("query_refs", []):
                    obs = {
                        "claim_id": claim["claim_id"],
                        **query_observation(PatchStore(), r, QueryReference.model_validate(ref)),
                    }
                    expected_queries.append(obs)
                    query_checks.append({"task_id": task["task_id"], **obs})
            assert expected_queries == r["agent_answer"]["query_observations"]
            assert expected_relations == r["agent_answer"]["relation_observations"]
            assert r["agent_answer"]["relation_validation"] == (
                "passed_for_declared_references" if expected_relations else "not_requested"
            )
        usage = r["metadata"]["agent"]["usage"]
        review = r["metadata"]["agent"].get("semantic_review", {})
        assert usage["charged_tokens"] <= 24000 and usage["decisions"] <= 8
        assert model_calls == usage["decisions"]
        ledger_rows = db.execute(
            "SELECT kind,result,charged_tokens FROM agent_actions WHERE run_id=?", (prediction["run_id"],)
        ).fetchall()
        assert sum(x[2] for x in ledger_rows) == usage["charged_tokens"] == prediction["charged_tokens"]
        assert (
            sum(x[0] == "model" and not (json.loads(x[1]) if x[1] else {}).get("usage") for x in ledger_rows)
            == usage["unknown_usage"]
        )
        relation_attempts = 0
        reference_failures = []
        for kind, result_text, charge in ledger_rows:
            if kind != "model" or not result_text:
                continue
            receipt = json.loads(result_text)
            decision = receipt.get("wire_decision") or receipt.get("decision") or {}
            if decision.get("tool") == "finish":
                relation_attempts += sum(
                    len(c.get("relation_refs", [])) for c in decision.get("arguments", {}).get("claims", [])
                )
            if receipt.get("error_code") in {"invalid_reference_type", "unknown_reference"}:
                reference_failures.append(
                    {
                        "error_code": receipt["error_code"],
                        "hints": receipt.get("reference_repair_hints", []),
                        "candidate_retained": bool(receipt.get("wire_decision")),
                    }
                )
        rejections = [
            call for call in r.get("tool_calls", []) if call["result"].get("error_code") == "invalid_relation_reference"
        ]
        observed_calls = any(
            call["tool"] == "get_neighbors"
            and call["result"]["status"] in {"ok", "cached"}
            and any(e["relation_type"] == "CALLS" for e in call["result"]["data"].get("relations", []))
            for call in r.get("tool_calls", [])
        )
        count_refs = sum(len(c.get("relation_refs", [])) for c in r.get("agent_answer", {}).get("claims", []))
        if review.get("reason") == "source_coverage_blocks_revision":
            assert review_actions == 0
            assert (
                db.execute("SELECT 1 FROM agent_actions WHERE action_id=?", (review["action_id"],)).fetchone() is None
            )
            wire_id = review["prepared_wire_artifact_id"]
            prepared = json.loads(
                db.execute(
                    "SELECT data FROM agent_artifacts WHERE run_id=? AND artifact_id=?", (prediction["run_id"], wire_id)
                ).fetchone()[0]
            )
            assert digest(prepared) == wire_id
            context = decode(json.loads(prepared["messages"][-1]["content"]))
            supplied = set()
            for record in context["source_records"]:
                for view in record["evidence_views"]:
                    ev = get("evidence", view["evidence_id"])
                    supplied.add(view["evidence_id"])
                    assert (
                        digest(ev) == view["evidence_id"]
                        and ev["snapshot_id"] == record["snapshot_id"]
                        and ev["path"] == record["path"]
                    )
                    assert (ev["start"], ev["end"]) == (view["start"], view["end"])
                    source = "\n".join(
                        [line.split(": ", 1)[1] for line in record["numbered_source"].split("\n")][
                            view["start"] - record["start"] : view["end"] - record["start"] + 1
                        ]
                    )
                    assert source == ev["source"] and digest(source) == ev["content_hash"]
                    review_views.append(
                        {
                            "task_id": task["task_id"],
                            "wire_artifact_id": wire_id,
                            "evidence_id": view["evidence_id"],
                            "prepared_only": True,
                        }
                    )
            expected = review_readiness(
                review_requirements(PatchStore(), r, draft[-1]), supplied, {f["side"] for f in context["fact_catalog"]}
            )
            assert expected == review["review_targets"] == context["review_targets"]
            assert any("replace" not in t["allowed_decisions"] for t in expected)

        rows.append(
            {
                "task_id": task["task_id"],
                "run_id": prediction["run_id"],
                "relation_ref_attempts": relation_attempts,
                "finish_reference_failures": reference_failures,
                "observed_calls_available": observed_calls,
                "relation_reference_rejections": len(rejections),
                "declared_relation_count": count_refs,
                "symbol_error_diagnostics": error_bindings,
                "completion_reason": r["metadata"]["agent"]["completion_reason"],
                "review_status": review.get("status"),
                "review_reason": review.get("reason"),
                "charged_tokens": usage["charged_tokens"],
                "review_model_calls": review_actions,
                "review_charged_tokens": review_tokens,
                "unknown_usage": usage["unknown_usage"],
                "answer_changed": bool(draft and draft[-1] != r.get("agent_answer")),
                "report_hash": prediction["report_hash"],
            }
        )
    shards.append({"path": str(path.relative_to(ROOT)), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
assert len(rows) == 30 and {r["task_id"] for r in rows} == set(protocol["task_ids"])
shards = list({s["path"]: s for s in shards}.values())
assert sum(r["charged_tokens"] for r in rows) <= protocol["full30_cap"]
result = {
    "scope": protocol["scope"],
    "implementation_hash": protocol["implementation_hash"],
    "auditor_implementation_hash": auditor_hash,
    "code_equivalence": code_equivalence,
    "formal_scoring_allowed": False,
    "formal_business_success_rate": None,
    "tasks": len(rows),
    "completion_reasons": dict(Counter(r["completion_reason"] for r in rows)),
    "relation_attempt_tasks": sum(r["relation_ref_attempts"] > 0 for r in rows),
    "finish_reference_failure_count": sum(len(r["finish_reference_failures"]) for r in rows),
    "relation_adoption_tasks": sum(r["declared_relation_count"] > 0 for r in rows),
    "relation_rejection_count": sum(r["relation_reference_rejections"] for r in rows),
    "observed_call_tasks": sum(r["observed_calls_available"] for r in rows),
    "charged_tokens": sum(r["charged_tokens"] for r in rows),
    "unknown_usage": sum(r["unknown_usage"] for r in rows),
    "review_status_counts": dict(Counter(r["review_status"] for r in rows)),
    "review_model_calls": sum(r["review_model_calls"] for r in rows),
    "review_charged_tokens": sum(r["review_charged_tokens"] for r in rows),
    "answer_changes": sum(r["answer_changed"] for r in rows),
    "review_source_view_checks": len(review_views),
    "declared_query_checks": len(query_checks),
    "declared_relation_checks": len(relation_checks),
    "unresolved_line_checks": len(source_line_checks),
    "citation_checks": len(citations),
    "neighbor_binding_checks": len(bindings),
    "displayed_named_neighbors": sum(
        len(b["call_neighbors"]) for b in bindings if b["scope"] in {"displayed", "retained"}
    ),
    "rows": rows,
    "source_shards": shards,
}
(OUT / "audit.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
(OUT / "integrity.json").write_text(
    json.dumps(
        {
            "neighbor_bindings": bindings,
            "citations": citations,
            "unresolved_lines": source_line_checks,
            "declared_queries": query_checks,
            "declared_relations": relation_checks,
            "review_source_views": review_views,
        },
        ensure_ascii=False,
        indent=2,
    )
    + "\n"
)
(OUT / "request-traces.json").write_text(
    json.dumps({"traces": request_traces, "patch_checks": patch_checks}, ensure_ascii=False, indent=2) + "\n"
)
print(json.dumps(result, ensure_ascii=False, indent=2))
