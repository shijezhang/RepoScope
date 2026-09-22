"""Run frozen public development tasks without test execution or gold-label access."""

import argparse
import atexit
import fcntl
import json
import re
import subprocess
import time
import uuid
from pathlib import Path

from reposcope.agent.runtime import AgentRuntime, implementation_hash
from reposcope.config import Settings
from reposcope.graph.store import Store
from reposcope.jobs.worker import Worker
from reposcope.models import digest

ROOT = Path(__file__).resolve().parents[2]


class ReadOnlyInvestigation(AgentRuntime):
    def schemas(self):
        offered = super().schemas()
        offered.pop("run_tests", None)
        return offered


def save(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tasks", type=Path, default=ROOT / "benchmarks/agent/review-2026-09-19-v3/tasks.json")
    parser.add_argument("--ids", nargs="+")
    parser.add_argument("--tokens", type=int, default=24000)
    parser.add_argument("--decisions", type=int, default=8)
    parser.add_argument("--max-model-tokens", type=int, default=480000)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--semantic-review", action="store_true")
    parser.add_argument("--resume", type=Path)
    args = parser.parse_args()
    all_tasks = json.loads(args.tasks.read_text())
    tasks = [task for task in all_tasks if not args.ids or task["task_id"] in args.ids]
    if not tasks or (args.ids and set(args.ids) != {task["task_id"] for task in tasks}):
        parser.error("Unknown or empty task selection")
    for task in tasks:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", task["task_id"]):
            parser.error("Invalid task identifier")
        repository = (ROOT / task["repository"]).resolve()
        if not any(
            repository.is_relative_to(ROOT / prefix)
            for prefix in ("artifacts/repositories", "artifacts/benchmark-replay")
        ):
            parser.error("This runner only permits the prepared public repository/fixture roots")
        if not all(re.fullmatch(r"[0-9a-f]{40}", task[side]) for side in ("base_sha", "head_sha")):
            parser.error("Tasks require immutable SHA values")
        for side in ("base_sha", "head_sha"):
            subprocess.run(
                ["git", "-C", str(repository), "cat-file", "-e", task[side] + "^{commit}"],
                check=True,
                capture_output=True,
            )
    root = args.resume or ROOT / "artifacts/agent-upgrade" / ("dataset-" + uuid.uuid4().hex)
    root.mkdir(parents=True, exist_ok=True)
    lock = (root / "runner.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        lock.close()
        raise RuntimeError("This dataset run is still owned by another live process") from exc
    atexit.register(lock.close)
    path = root / "result.json"
    configuration = {
        "tokens": args.tokens,
        "decisions": args.decisions,
        "max_model_tokens": args.max_model_tokens,
        "prepare_only": args.prepare_only,
        "semantic_review": args.semantic_review,
        "test_policy": "read-only; run_tests never offered",
    }
    if args.resume:
        document = json.loads(path.read_text())
        if (
            document["tasks_hash"] != digest(tasks)
            or document["configuration"] != configuration
            or document["implementation_hash"] != implementation_hash()
        ):
            raise ValueError("Resume must retain the same tasks, code and execution conditions")
    else:
        document = {
            "scope": "Unreviewed public development predictions for human review; not a formal quality benchmark",
            "implementation_hash": implementation_hash(),
            "runner_hash": digest(Path(__file__).read_text()),
            "tasks_hash": digest(tasks),
            "tasks": tasks,
            "configuration": configuration,
            "predictions": [],
            "status": "running",
            "current": None,
        }
    save(path, document)
    for task in tasks:
        if document["implementation_hash"] != implementation_hash():
            raise RuntimeError("Implementation changed during the dataset run; stop rather than mixing versions")
        if any(row["task_id"] == task["task_id"] for row in document["predictions"]):
            continue
        charged = sum(row.get("charged_tokens", 0) for row in document["predictions"])
        if not args.prepare_only and charged + args.tokens > args.max_model_tokens:
            document["status"] = "budget_stopped"
            save(path, document)
            break
        store = Store(
            Settings(
                home=root / task["task_id"],
                agent_budget={"tokens": args.tokens, "decisions": args.decisions},
                agent_features={"semantic_review": args.semantic_review},
            )
        )
        repo = {"repo_id": task["task_id"], "name": task["task_id"], "path": str((ROOT / task["repository"]).resolve())}
        store.put("repositories", repo["repo_id"], repo)
        # Only the question and frozen source identities reach the worker/model.
        # Review templates, expected impacts, test-failure labels and origin metadata do not.
        payload = {
            "repo_id": repo["repo_id"],
            "base": task["base_sha"],
            "head": task["head_sha"],
            "question": task["question"],
            "agent": False,
            "allow_tests": False,
        }
        jid = store.enqueue("analysis", payload, key="frozen-task")
        document["current"] = {"task_id": task["task_id"], "run_id": jid, "home": str(store.settings.home)}
        save(path, document)
        started = time.monotonic()
        job = store.job(jid)
        if job["status"] == "queued":
            Worker(store).once()
            job = store.job(jid)
        if job["status"] != "completed" or not job["report"]:
            if job["status"] not in {"failed", "cancelled", "interrupted"}:
                raise RuntimeError("Prior worker may still be active; inspect its handle before resuming")
        elif not args.prepare_only and not job["report"].get("agent_answer"):
            # A partial run is never silently restarted; the runtime reconciles its ledger.
            try:
                result = ReadOnlyInvestigation(store, job["report"], backend="langgraph").run()
                phase = result.get("metadata", {}).get("agent", {}).get("phase")
                status = {
                    "await_input": "awaiting_input",
                    "needs_attention": "needs_attention",
                    "cancelled": "cancelled",
                    "interrupted": "interrupted",
                }.get(phase, "completed")
                store.update(jid, status, result=result)
            except Exception as exc:
                store.update(jid, "failed", error=json.dumps({"code": getattr(exc, "code", type(exc).__name__)}))
            job = store.job(jid)
        report = job["report"] or {}
        agent = report.get("metadata", {}).get("agent", {})
        row = {
            "task_id": task["task_id"],
            "run_id": jid,
            "status": job["status"],
            "base_sha": task["base_sha"],
            "head_sha": task["head_sha"],
            "seconds": time.monotonic() - started,
            "charged_tokens": agent.get("usage", {}).get("charged_tokens", 0),
            "annotation_status": "unreviewed",
            "semantic_success": None,
            "report_hash": digest(report),
            "report": report,
            "error": job["error"],
        }
        document["predictions"].append(row)
        document["current"] = None
        save(path, document)
        print(
            json.dumps(
                {
                    "task": task["task_id"],
                    "status": row["status"],
                    "reason": agent.get("completion_reason"),
                    "tokens": row["charged_tokens"],
                    "seconds": row["seconds"],
                    "output": str(path),
                }
            ),
            flush=True,
        )
    else:
        document["status"] = "completed"
        save(path, document)
    (root / "predictions.json").write_text(json.dumps(document["predictions"], ensure_ascii=False, indent=2) + "\n")
    print(
        json.dumps(
            {"output": str(path), "status": document["status"], "prediction_count": len(document["predictions"])}
        ),
        flush=True,
    )
    lock.close()


if __name__ == "__main__":
    main()
