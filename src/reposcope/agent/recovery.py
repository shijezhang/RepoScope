"""Rebuild a missing report revision from confirmed, scope-bound executor records."""

from copy import deepcopy

from reposcope.agent.state import AgentJournal
from reposcope.config import RepoScopeError
from reposcope.execution.runner import TestRunner
from reposcope.reports.render import validate_report


def reconcile_validation(store, run_id, owner):
    # The calling worker must own the resumed job. This function never starts a container.
    job = store.job(run_id)
    report = deepcopy(job["report"])
    if (
        job["owner"] != owner
        or not report
        or any(
            row.get("kind") == "comparison" and row.get("execution_id") == run_id
            for row in report.get("executions", [])
        )
    ):
        return False
    intents = [
        row
        for row in AgentJournal(store).actions(run_id)
        if row["kind"] == "validation" and row["status"] == "reserved"
    ]
    if len(intents) != 1:
        return False
    scope = intents[0]["request"]["scope"]
    if (
        scope["base"] != report["base"]
        or scope["head"] != report["head"]
        or scope["plan_id"] != report["test_plan"]["plan_id"]
    ):
        raise RepoScopeError("execution_scope_changed", "Execution intent no longer matches its report")
    runner = TestRunner(store)
    records = {}
    for suffix in ("collect-head", "collect-base", "head", "base"):
        try:
            records[suffix] = runner.get(run_id + "-" + suffix)
        except RepoScopeError as exc:
            if exc.code != "not_found":
                raise
    if not all(side in records for side in ("head", "base")):
        return False
    for side in ("head", "base"):
        row = records[side]
        if (
            row["snapshot_id"] != report[side]["snapshot_id"]
            or row.get("environment_hash") != scope["profile_hash"]
            or row.get("cleanup_status") != "completed"
            or row["status"] != "completed"
        ):
            return False
    from reposcope.jobs.worker import compare_results

    base_collection = records.get("collect-base", {})
    comparison = compare_results(
        records["base"],
        records["head"],
        set(base_collection.get("nodeids", [])) if base_collection.get("status") == "completed" else None,
    )
    existing = {row.get("execution_id") for row in report["executions"]}
    for key in ("collect-head", "collect-base"):
        if key in records and records[key]["execution_id"] not in existing:
            report["executions"].append({"kind": "collection", **records[key]})
    report["executions"].append(
        {
            "execution_id": run_id,
            "kind": "comparison",
            "base": records["base"],
            "head": records["head"],
            "comparison": comparison,
            "recovered_from_executor": True,
        }
    )
    report["test_plan"].update(
        status=records["head"]["status"],
        nodeids=records["head"].get("nodeids", []),
        strategy="recovered_execution_observation",
    )
    report["limitations"] = [
        text
        for text in report["limitations"]
        if text
        not in {
            "Tests have not been collected or executed for this plan",
            "Tests collected; selected tests have not completed execution",
        }
    ]
    report["limitations"].extend(
        [
            "Execution recovered from persisted runner records; the original selection explanation did not survive",
            "Selected tests passing does not prove all behavior safe; base/head failures need flakiness review",
        ]
    )
    report["revision"] += 1
    validate_report(store, report)
    return (
        store.update(
            run_id,
            job["state"],
            "Confirmed executor records recovered; no tests resubmitted",
            result=report,
            owner=owner,
        )
        is not False
    )
