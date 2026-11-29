"""Replay frozen failure contexts offline in copied stores; never dispatch a model."""

import argparse
import json
import sqlite3
import subprocess
import types
from pathlib import Path

from reposcope.agent.contracts import AgentAnswer
from reposcope.agent.references import ReferenceCodec, ReferenceProviderView
from reposcope.agent.state import AgentJournal
from reposcope.agent.working_context import prepare_context
from reposcope.config import RepoScopeError, Settings
from reposcope.graph.store import Store
from reposcope.llm.investigation import conservative_tokens, wire_request
from reposcope.models import digest

ROOT = Path(__file__).resolve().parents[2]


class WireOnlyProvider:
    request_bound = staticmethod(conservative_tokens)

    def prepare(self, context, schemas, history, output_tokens):
        return wire_request(context, schemas, history, "json", output_tokens)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", required=True, help="Existing commit containing the prior context packer")
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--ids", nargs="+", required=True)
    args = parser.parse_args()
    dataset = json.loads(args.dataset.read_text())
    args.output.mkdir(parents=True, exist_ok=False)
    # Own trusted repository code only. This is not target-repository execution.
    baseline = subprocess.check_output(
        ["git", "-C", str(ROOT), "show", args.baseline + ":src/reposcope/agent/working_context.py"], text=True
    )
    module = types.ModuleType("prior_context_packer")
    exec(compile(baseline, "prior-context-packer.py", "exec"), module.__dict__)
    homes = {tid: ROOT / Path(s["artifact"]).parent / tid for s in dataset["source_shards"] for tid in s["task_ids"]}
    predictions = {p["task_id"]: p for p in dataset["predictions"]}
    results = []
    for tid in args.ids:
        pred = predictions[tid]
        prior = homes[tid] / "reposcope.sqlite3"
        outcomes = {}
        for name, prepare in (("prior", module.prepare_context), ("candidate", prepare_context)):
            store = Store(Settings(home=args.output / tid / name))
            with sqlite3.connect(prior.resolve().as_uri() + "?mode=ro", uri=True) as source, store.connect() as dest:
                source.backup(dest)
            journal = AgentJournal(store)
            state = journal.load(pred["run_id"])
            remaining = state["budget"]["tokens"] - pred["report"]["metadata"]["agent"]["usage"]["charged_tokens"]
            view = ReferenceProviderView(WireOnlyProvider(), ReferenceCodec(state["references"]))
            try:
                wire, packing = prepare(
                    pred["report"], state, view, {"finish": AgentAnswer.model_json_schema()}, remaining, journal
                )
                context = json.loads(wire["messages"][-1]["content"])
                outcomes[name] = {
                    "status": "admitted",
                    "packing": packing,
                    "latest_result": context.get("history", [{}])[-1].get("result"),
                    "wire_hash": digest(wire),
                }
                (store.settings.home / "offline-wire.json").write_text(
                    json.dumps(wire, ensure_ascii=False, indent=2) + "\n"
                )
            except RepoScopeError as exc:
                outcomes[name] = {"status": "rejected", "error_code": exc.code, "message": str(exc)}
        results.append(
            {
                "task_id": tid,
                "run_id": pred["run_id"],
                "report_hash": pred["report_hash"],
                "remaining_tokens": remaining,
                "outcomes": outcomes,
            }
        )
    result = {
        "scope": "Offline packing replay only; not model success or checkpoint migration",
        "baseline_commit": args.baseline,
        "external_requests": 0,
        "original_stores_modified": False,
        "cases": results,
    }
    (args.output / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(
        json.dumps(
            [
                {"task_id": row["task_id"], **{key: value["status"] for key, value in row["outcomes"].items()}}
                for row in results
            ]
        )
    )


if __name__ == "__main__":
    main()
