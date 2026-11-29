"""Shared scripted provider, answers and reference fixtures for investigation tests."""

import json

from reposcope.agent.runtime import AgentRuntime
from reposcope.llm.investigation import wire_request
from reposcope.llm.provider import Decision


class ScriptedProvider:
    model, base_url, mode = "scripted-fixture", "test", "json"

    def __init__(self, decisions):
        self.decisions = iter(decisions)
        self.calls = []
        self.last_receipt = None

    def prepare(self, context, schemas, history, output_tokens):
        return wire_request(context, schemas, history, self.mode, output_tokens)

    def decide_wire(self, wire, timeout=25):
        self.calls.append(wire)
        value = next(self.decisions)
        if callable(value):
            value = value(wire)
        self.last_receipt = {"usage": {"prompt_tokens": 100, "completion_tokens": 50}}
        if isinstance(value, Exception):
            raise value
        return Decision.model_validate(value)


def answer(report):
    return {
        "tool": "finish",
        "arguments": {
            "summary": "The changed function has potential structural impact; behavior is not verified.",
            "claims": [
                {
                    "claim_id": "c1",
                    "text": "total has changed source",
                    "status": "inferred",
                    "evidence_ids": [report["impacts"][0]["evidence_id"]],
                }
            ],
            "unknowns": ["Tests have not established behavior"],
            "completeness": "partial",
        },
        "summary": "Answer with source evidence",
    }


def reviewed_answer(wire):
    context = json.loads(wire["messages"][-1]["content"])
    assert context["semantic_review"] == "source-review-v4.1-fact-catalog"
    pair = context["source_pairs"][0]
    for side in ("base", "head"):
        assert any(
            view["evidence_id"] == pair[side]["evidence_id"]
            for record in context["source_records"]
            for view in record["evidence_views"]
        )
    assert "source" not in pair["base"]  # Catalog metadata is not a second source body.
    facts = [
        {
            "fact_id": next(
                f["fact_id"]
                for f in context["fact_catalog"]
                if f["side"] == side and f["evidence_id"] == pair[side]["evidence_id"]
            )
        }
        for side in ("base", "head")
    ]
    return {
        "tool": "finish",
        "summary": "Review source",
        "arguments": {
            "checks": [
                {
                    "claim_id": None,
                    "facts": facts,
                    "decision": "replace",
                    "replacement": "Base returns x; Head returns x + 1. Runtime behavior remains untested.",
                },
                {
                    "claim_id": "c1",
                    "facts": facts,
                    "decision": "replace",
                    "replacement": "Return expression changes from x to x + 1.",
                },
            ]
        },
    }


def observed_call_fixture(store, investigation):
    runtime = AgentRuntime(store, investigation, ScriptedProvider([]))
    runtime._plan()
    snap = store.snapshot(investigation["base"]["snapshot_id"])
    total = next(s for s in snap.symbols if s.qualname == "total")
    args = {"snapshot_id": snap.snapshot_id, "symbol_id": total.symbol_id}
    result = runtime.registry.invoke("get_neighbors", args, "observed").model_dump()
    result["artifact_id"] = runtime.journal.artifact(runtime.run_id, result["data"])
    runtime.save(
        history=[
            {
                "call_id": "observed",
                "tool": "get_neighbors",
                "arguments": args,
                "summary": "Observed query",
                "result": result,
            }
        ]
    )
    index = next(i for i, e in enumerate(result["data"]["relations"]) if e["relation_type"] == "CALLS")
    ref = {"artifact_id": result["artifact_id"], "edge_index": index}
    payload = {
        "summary": "One observed static call",
        "claims": [{"claim_id": "c1", "text": "order calls total in Base", "kind": "relation", "relation_refs": [ref]}],
    }
    return runtime, result, ref, payload


def migration_fixture(store, investigation):
    from reposcope.agent.references import ReferenceCodec

    runtime, result, ref, payload = observed_call_fixture(store, investigation)
    codec = ReferenceCodec()
    raw = codec.transform(answer(investigation)["arguments"])
    artifact = codec.transform({"artifact_id": ref["artifact_id"]})["artifact_id"]
    raw["claims"].append(
        {
            "claim_id": "q1",
            "kind": "unresolved",
            "text": "No additional callers were identified in this bounded query",
            "status": "unknown",
            "evidence_ids": [artifact],
            "limitations": ["Not proof of absence"],
        }
    )
    runtime.save(
        references=codec.references,
        feedback={"reference_repair_draft_json": json.dumps(raw)},
        repairs=1,
        finish_only=True,
    )
    return runtime, codec, raw
