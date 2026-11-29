"""Deterministic base/head test-result comparison, independent of job orchestration."""


def compare_results(base, head, base_catalog):
    comparable = (
        bool(base.get("comparison_hash"))
        and base.get("comparison_hash") == head.get("comparison_hash")
        and bool(base.get("environment_hash"))
        and base.get("environment_hash") == head.get("environment_hash")
    )
    old = {row["nodeid"]: row["status"] for row in base.get("results", [])}
    rows = []
    for row in head.get("results", []):
        nodeid, status = row["nodeid"], row["status"]
        before = old.get(nodeid, "not_run")
        finding = "inconclusive"
        if status in {"failed", "error"}:
            if base_catalog is not None and nodeid not in base_catalog:
                finding = "new_test_failure"
            elif comparable and before == "passed":
                finding = "suspected_regression" if status == "failed" else "head_execution_error"
            elif comparable and before in {"failed", "error"}:
                finding = "existing_failure"
            else:
                finding = "head_validation_failure"
        elif status == "passed":
            finding = "passed_both" if comparable and before == "passed" else "head_passed"
        rows.append({"nodeid": nodeid, "base_status": before, "head_status": status, "finding": finding})
    return {
        "comparable": comparable,
        "status": "suspected_regression"
        if any(r["finding"] == "suspected_regression" for r in rows)
        else "inconclusive",
        "tests": rows,
        "reason": "Single execution cannot exclude flakiness; base/head comparison requires matching test assets, configuration and environment",
    }
