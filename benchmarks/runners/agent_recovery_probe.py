"""Real Docker recovery across the executor/report persistence boundary.

Decisions are scripted to isolate recovery correctness, not presented as model quality.
"""

import json
import time
import uuid
from pathlib import Path
from unittest.mock import patch

from benchmarks.runners.case_locator import locate_case
from reposcope.agent.contracts import ResumeInput
from reposcope.agent.state import AgentJournal
from reposcope.config import Settings
from reposcope.execution.runner import TestRunner
from reposcope.graph.store import Store
from reposcope.jobs.worker import Worker
from reposcope.llm.investigation import wire_request
from reposcope.llm.provider import Decision
from reposcope.models import digest

ROOT = Path(__file__).resolve().parents[2]


def main():
    root = ROOT / "artifacts/agent-upgrade" / ("recovery-" + uuid.uuid4().hex)
    store = Store(Settings(home=root / "state", lease_seconds=2, agent_features={"planning": False}))
    case = locate_case("fixture-01")
    repo = {"repo_id": "fixture-01", "path": str(ROOT / case["replay_repository"]), "profile_id": "fixture"}
    store.put("repositories", repo["repo_id"], repo)
    (store.settings.home / "profiles").mkdir()
    (store.settings.home / "profiles/fixture.json").write_bytes(
        (ROOT / "artifacts/state/profiles/fixture.json").read_bytes()
    )
    jid = store.enqueue(
        "analysis",
        {
            "repo_id": repo["repo_id"],
            "base": case["base"],
            "head": case["head"],
            "agent": True,
            "agent_backend": "langgraph",
            "allow_tests": True,
            "question": "Compare registered tests and preserve uncertainty",
        },
    )

    class Scripted:
        model, mode, base_url = "scripted-recovery-probe", "json", "test"

        def __init__(self):
            self.last_receipt = None

        def prepare(self, context, schemas, history, output_tokens):
            return wire_request(context, schemas, history, self.mode, output_tokens)

        def decide_wire(self, wire, timeout=25):
            report = store.job(jid)["report"]
            self.last_receipt = {"usage": {"prompt_tokens": 0, "completion_tokens": 0}}
            if any(row.get("kind") == "comparison" for row in report["executions"]):
                return Decision(
                    tool="finish",
                    arguments={
                        "summary": "Recovered the recorded comparison; semantic quality is not evaluated by this scripted probe.",
                        "execution_refs": [{"execution_id": jid, "kind": "comparison"}],
                        "unknowns": ["Flakiness and untested behavior remain unresolved"],
                        "completeness": "partial",
                    },
                    summary="Consume recovered execution facts",
                )
            return Decision(
                tool="run_tests",
                arguments={"run_id": jid, "plan_id": report["test_plan"]["plan_id"]},
                summary="Request the one authorized validation",
            )

    original_update = store.update
    injected = False

    def crash_before_report(run_id, state, message="", **kwargs):
        nonlocal injected
        if message == "Test evidence appended as new report revision" and not injected:
            injected = True
            raise KeyboardInterrupt("Injected after executor persistence and before report persistence")
        return original_update(run_id, state, message, **kwargs)

    evidence = {
        "scope": "Scripted decisions + real Docker; engineering fault injection, not model/gold quality",
        "run_id": jid,
        "case": case,
        "lease_seconds": store.settings.lease_seconds,
    }
    started = time.monotonic()
    try:
        with (
            patch("reposcope.agent.runtime.InvestigationProvider", Scripted),
            patch.object(store, "update", crash_before_report),
        ):
            Worker(store).once()
    except KeyboardInterrupt:
        pass
    with store.connect() as db:
        before = [dict(row) for row in db.execute("SELECT * FROM executions ORDER BY id")]
    evidence["before_recovery"] = {
        "job_status": store.job(jid)["status"],
        "execution_count": len(before),
        "report_comparisons": sum(row.get("kind") == "comparison" for row in store.job(jid)["report"]["executions"]),
    }
    # The short lease is an explicit test configuration; do not forge process completion.
    lease = store.job(jid)["lease"]
    if lease and lease > time.time():
        time.sleep(lease - time.time() + 0.1)
    Worker(store).once()
    journal = AgentJournal(store)
    state = journal.load(jid)
    journal.resume(jid, ResumeInput(version=state["version"], action="continue"))
    with (
        patch("reposcope.agent.runtime.InvestigationProvider", Scripted),
        patch.object(TestRunner, "run", side_effect=AssertionError("Resume resubmitted a test")),
        patch.object(TestRunner, "collect", side_effect=AssertionError("Resume recollected tests")),
    ):
        Worker(store).once()
    job = store.job(jid)
    with store.connect() as db:
        after = [dict(row) for row in db.execute("SELECT * FROM executions ORDER BY id")]
    report = job["report"]
    comparisons = [row for row in report["executions"] if row.get("kind") == "comparison"]
    checks = {
        "fault_injected": injected,
        "executor_before_report": len(before) == 4 and evidence["before_recovery"]["report_comparisons"] == 0,
        "executor_records_unchanged": digest(before) == digest(after),
        "one_recovered_comparison": len(comparisons) == 1 and comparisons[0].get("recovered_from_executor") is True,
        "resumed_answer": report.get("metadata", {}).get("agent", {}).get("completion_reason") == "model_finished",
        "completed": job["status"] == "completed",
    }
    evidence.update(
        checks=checks,
        seconds=time.monotonic() - started,
        report=report,
        status="completed" if all(checks.values()) else "failed",
    )
    (root / "result.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"output": str(root / "result.json"), "checks": checks, "status": evidence["status"]}), flush=True)
    if evidence["status"] != "completed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
