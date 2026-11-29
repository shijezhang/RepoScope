"""Independent real-provider development runs, never a formal semantic benchmark."""

import argparse
import json
import os
import subprocess
import time
import uuid
from pathlib import Path

from benchmarks.runners.case_locator import locate_case
from reposcope.agent.contracts import AgentBudget
from reposcope.config import Settings
from reposcope.graph.store import Store
from reposcope.jobs.worker import Worker
from reposcope.llm.config import provider_settings
from reposcope.models import digest

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", nargs="+", default=["fixture-01", "fixture-04"])
    parser.add_argument(
        "--backend", choices=["durable", "langgraph", "legacy", "fixed", "single-shot"], default="durable"
    )
    parser.add_argument(
        "--ablation", choices=["none", "no-planning", "no-graph", "no-adaptive", "no-context"], default="none"
    )
    parser.add_argument("--mode", choices=["json", "native"], default="json")
    parser.add_argument("--allow-tests", action="store_true")
    parser.add_argument("--tokens", type=int, default=12000)
    parser.add_argument("--decisions", type=int, default=6)
    parser.add_argument("--output-tokens", type=int, default=1200)
    parser.add_argument(
        "--question",
        default="Investigate this change. Explain affected code with evidence, distinguish static inference from behavior, and preserve unknowns. Use an authorized test comparison only if needed.",
    )
    parser.add_argument("--resume", type=Path)
    parser.add_argument(
        "--run-root", type=Path, help="New immutable experiment directory; use --resume for an existing one"
    )
    args = parser.parse_args()
    if args.backend == "legacy":
        if args.tokens != 12000 or args.decisions != 6 or args.mode != "json":
            parser.error("The legacy arm has fixed 12000 tokens, 6 decisions, JSON mode")
        # Controlled comparison adapter only: normalize the generation cap without editing legacy code.
        import reposcope.llm.messages as legacy_messages
        import reposcope.llm.provider as legacy_provider

        legacy_messages.OUTPUT_TOKENS = args.output_tokens
        legacy_provider.OUTPUT_TOKENS = args.output_tokens
    if any(
        case not in {"fixture-01", "fixture-02", "fixture-03", "fixture-04", "fixture-05", "fixture-06"}
        for case in args.cases
    ):
        parser.error("This development probe only sends the public self-authored fixture sources")
    os.environ["REPOSCOPE_LLM_TOOL_MODE"] = args.mode
    budget = AgentBudget(tokens=args.tokens, decisions=args.decisions, output_tokens=args.output_tokens).model_dump()
    features = {
        "no-planning": {"planning": False},
        "no-graph": {"graph_expansion": False},
        "no-adaptive": {"adaptive_queries": False},
        "no-context": {"context_packing": False},
    }.get(args.ablation, {})
    if args.backend == "single-shot":
        features = {**features, "single_shot": True}
    config = provider_settings() if args.backend != "fixed" else {}
    if args.resume and args.run_root:
        parser.error("Use either --run-root or --resume")
    root = args.resume or args.run_root or ROOT / "artifacts/agent-upgrade" / ("probe-" + uuid.uuid4().hex)
    if not args.resume and root.exists():
        parser.error("A new run root must not already exist")
    root.mkdir(parents=True, exist_ok=True)
    output = root / "result.json"
    if args.resume:
        document = json.loads(output.read_text())
        current_source = digest(
            {str(p.relative_to(ROOT)): digest(p.read_text()) for p in (ROOT / "src/reposcope").rglob("*.py")}
        )
        if document["source_hash"] != current_source:
            raise ValueError("Source changed; an existing experiment cannot resume under different code")
        if document["configuration"] != {
            "backend": args.backend,
            "mode": args.mode,
            "allow_tests": args.allow_tests,
            "budget": budget,
            "question": args.question,
            "cases": args.cases,
            "features": features,
        }:
            raise ValueError("Resume must use the same frozen configuration")
    else:
        document = {
            "run_id": root.name,
            "scope": "Unreviewed engineering development probe; no formal quality claim",
            "source_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
            "source_hash": digest(
                {str(p.relative_to(ROOT)): digest(p.read_text()) for p in (ROOT / "src/reposcope").rglob("*.py")}
            ),
            "configuration": {
                "backend": args.backend,
                "mode": args.mode,
                "allow_tests": args.allow_tests,
                "budget": budget,
                "question": args.question,
                "cases": args.cases,
                "features": features,
            },
            "provider": {key: config.get(key) for key in ("base_url", "model")},
            "results": [],
            "status": "running",
        }
        output.write_text(json.dumps(document, indent=2) + "\n")
    for case_id in args.cases:
        if any(row["case_id"] == case_id for row in document["results"]):
            continue
        case = locate_case(case_id)
        home = root / case_id
        store = Store(Settings(home=home, agent_budget=budget, agent_features=features))
        (home / "profiles").mkdir(exist_ok=True)
        (home / "profiles/fixture.json").write_bytes((ROOT / "artifacts/state/profiles/fixture.json").read_bytes())
        store.put(
            "repositories",
            case_id,
            {
                "repo_id": case_id,
                "name": case_id,
                "path": str(ROOT / case["replay_repository"]),
                "profile_id": "fixture",
            },
        )
        payload = {
            "repo_id": case_id,
            "base": case["base"],
            "head": case["head"],
            "mode": "direct",
            "question": args.question,
            "agent": args.backend not in {"fixed", "single-shot"},
            "agent_backend": args.backend,
            "allow_tests": args.allow_tests,
        }
        jid = store.enqueue("analysis", payload, key="frozen-probe")
        job = store.job(jid)
        started = time.monotonic()
        if job["status"] == "queued":
            Worker(store).once()
        elif job["status"] not in {
            "completed",
            "failed",
            "cancelled",
            "awaiting_input",
            "needs_attention",
            "interrupted",
        }:
            raise RuntimeError("Prior worker may still be active; inspect its handle before resuming")
        job = store.job(jid)
        if args.backend == "single-shot" and not (job.get("report") or {}).get("agent_answer"):
            from reposcope.agent.runtime import AgentRuntime

            if job["status"] != "completed" or not job["report"]:
                raise RuntimeError("Single-shot arm requires its fixed-flow report first")
            final = AgentRuntime(store, job["report"], backend="durable").run()
            store.update(jid, "completed", result=final)
            job = store.job(jid)
        report = job["report"] or {}
        row = {
            "case_id": case_id,
            "run_id": jid,
            "state_home": str(home),
            "case": case,
            "status": job["status"],
            "error": job["error"],
            "seconds": time.monotonic() - started,
            "agent": report.get("metadata", {}).get("agent"),
            "answer": report.get("agent_answer"),
            "test_status": report.get("test_plan", {}).get("status"),
            "report": report,
        }
        document["results"].append(row)
        output.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        print(
            json.dumps(
                {
                    "case": case_id,
                    "status": row["status"],
                    "seconds": row["seconds"],
                    "agent_reason": (row["agent"] or {}).get("completion_reason"),
                    "answer": (row["answer"] or {}).get("summary"),
                    "output": str(output),
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
    document["status"] = "completed"
    output.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
