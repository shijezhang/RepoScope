"""Frozen, randomized engineering comparisons. No automatic semantic/gold scoring."""

import argparse
import json
import os
import random
import subprocess
import sys
import time
import uuid
from pathlib import Path

from reposcope.models import digest

ROOT = Path(__file__).resolve().parents[2]
QUESTION = (
    "Does the change alter behavior detected by the registered test pool? Use the authorized base/head validation, "
    "inspect its feedback, and give a concise evidence-bound answer preserving unknown dynamic behavior."
)
ARMS = {
    "product-fixed": ("fixed", "none"),
    "legacy-normalized": ("legacy", "none"),
    "single-shot": ("single-shot", "none"),
    "investigation": ("langgraph", "none"),
    "no-planning": ("langgraph", "no-planning"),
    "no-graph": ("langgraph", "no-graph"),
    "no-adaptive": ("langgraph", "no-adaptive"),
    "no-context": ("langgraph", "no-context"),
}


def save(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def source_hash():
    return digest({str(p.relative_to(ROOT)): digest(p.read_text()) for p in (ROOT / "src/reposcope").rglob("*.py")})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--arms", nargs="+", choices=ARMS, default=list(ARMS)[:4])
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seed", type=int, default=20260919)
    parser.add_argument("--max-model-tokens", type=int, default=240000)
    parser.add_argument("--resume", type=Path)
    args = parser.parse_args()
    if not 1 <= args.repeats <= 5:
        parser.error("Development matrices allow 1 to 5 predeclared repeats")
    root = args.resume or ROOT / "artifacts/agent-upgrade" / ("matrix-" + uuid.uuid4().hex)
    root.mkdir(parents=True, exist_ok=True)
    path = root / "matrix.json"
    if args.resume:
        document = json.loads(path.read_text())
        if document["source_hash"] != source_hash():
            raise ValueError("Code changed; create a new comparison rather than mixing implementations")
        if document.get("current"):
            current = document["current"]
            # A PID alone is not proof of either completion or safe restart.
            probe_path = Path(current["root"]) / "result.json"
            if not probe_path.exists() or json.loads(probe_path.read_text()).get("status") != "completed":
                raise RuntimeError(
                    "Prior experiment has no terminal result; inspect its actual process handle before continuing"
                )
            document["current"] = None
    else:
        order = [(arm, repeat) for repeat in range(args.repeats) for arm in args.arms]
        random.Random(args.seed).shuffle(order)
        document = {
            "scope": "Unreviewed engineering comparison; not formal B0-B4 or semantic success",
            "source_hash": source_hash(),
            "runner_hash": digest(Path(__file__).read_text()),
            "question": QUESTION,
            "cases": ["fixture-01", "fixture-04"],
            "order": order,
            "seed": args.seed,
            "repeats": args.repeats,
            "max_model_tokens": args.max_model_tokens,
            "conditions": {
                "tokens_per_case": 12000,
                "decisions": 6,
                "output_tokens": 1200,
                "agent_seconds": 60,
                "tests_per_case": "one base/head validation",
                "allow_tests": True,
                "state_isolation": "independent Store per arm/case/repeat",
                "cache_condition": "fresh RepoScope state, shared prebuilt Docker images and OS caches; order randomized",
                "timing": "worker wall time, excluding interpreter startup",
                "legacy_adapter": "generation cap normalized to 1200; historical 600-cap baseline retained separately",
            },
            "results": [],
            "current": None,
            "status": "running",
        }
    save(path, document)
    for arm, repeat in document["order"]:
        key = f"{arm}-{repeat + 1}"
        if any(row["key"] == key for row in document["results"]):
            continue
        consumed = sum(row["charged_tokens"] for row in document["results"])
        if arm != "product-fixed" and consumed + 24000 > document["max_model_tokens"]:
            document["status"] = "budget_stopped"
            save(path, document)
            break
        if source_hash() != document["source_hash"]:
            raise RuntimeError("Source changed during matrix; retain existing results and stop")
        backend, ablation = ARMS[arm]
        probe_root = root / key
        resume = probe_root.exists()
        command = [
            sys.executable,
            "-m",
            "benchmarks.runners.agent_investigation_probe",
            "--backend",
            backend,
            "--ablation",
            ablation,
            "--allow-tests",
            "--mode",
            "json",
            "--tokens",
            "12000",
            "--decisions",
            "6",
            "--output-tokens",
            "1200",
            "--question",
            QUESTION,
            "--resume" if resume else "--run-root",
            str(probe_root),
        ]
        started = time.time()
        with (root / (key + ".log")).open("a") as log:
            child = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, env=os.environ.copy())
            document["current"] = {"key": key, "pid": child.pid, "root": str(probe_root), "started": started}
            save(path, document)
            returncode = child.wait()
        result_path = probe_root / "result.json"
        probe = json.loads(result_path.read_text()) if result_path.exists() else {"results": [], "status": "failed"}
        rows, charged = [], 0
        for row in probe["results"]:
            agent = row.get("agent") or {}
            usage = agent.get("usage") or {}
            unknown = usage.get("unknown_usage", usage.get("unknown_token_usage", 0))
            tokens = usage.get("charged_tokens", usage.get("input_tokens", 0) + usage.get("output_tokens", 0))
            if unknown and "charged_tokens" not in usage:
                tokens = 12000
            charged += tokens
            comparisons = [
                item for item in row.get("report", {}).get("executions", []) if item.get("kind") == "comparison"
            ]
            rows.append(
                {
                    "case_id": row["case_id"],
                    "run_id": row["run_id"],
                    "status": row["status"],
                    "seconds": row["seconds"],
                    "charged_tokens": tokens,
                    "unknown_usage": unknown,
                    "test_status": row.get("test_status"),
                    "validation_count": len(comparisons),
                    "comparable_validation": any(
                        item.get("comparison", {}).get("comparable", False) for item in comparisons
                    ),
                    "model_finished": agent.get("completion_reason") == "model_finished" if agent else None,
                    "reference_validated_answer": (row.get("answer") or {}).get("reference_validation") == "passed"
                    if arm not in {"product-fixed", "legacy-normalized"}
                    else None,
                    "semantic_success": None,
                    "reason": agent.get("completion_reason"),
                }
            )
        document["results"].append(
            {
                "key": key,
                "arm": arm,
                "repeat": repeat + 1,
                "returncode": returncode,
                "artifact": str(result_path),
                "charged_tokens": charged,
                "cases": rows,
                "missing_cases": sorted(set(document["cases"]) - {row["case_id"] for row in rows}),
            }
        )
        document["current"] = None
        save(path, document)
        print(json.dumps({"key": key, "charged_tokens": charged, "cases": rows, "matrix": str(path)}), flush=True)
    else:
        document["status"] = "completed"
        save(path, document)
    print(
        json.dumps({"matrix": str(path), "status": document["status"], "experiments": len(document["results"])}),
        flush=True,
    )


if __name__ == "__main__":
    main()
