"""Deterministic test-plan selection from impact candidates and version-bound coverage.

Base call-phase coverage is a recommendation clue, never head verification.
This module is storage-free: the caller supplies coverage records and the time budget.
"""

from reposcope.analysis.selection import select_tests
from reposcope.coverage import binding, validity


def select_test_plan(report, base, head, collection, base_collection, coverage_records, test_seconds):
    pool = collection["nodeids"]
    reasons = [r for r in report["test_plan"].get("reasons", []) if not r.startswith("Coverage unavailable")]
    if base.diagnostics or head.diagnostics or base.unresolved or head.unresolved:
        reasons.append("Parser diagnostics or unresolved calls require full test pool")
    if any("truncated" in text for text in report.get("limitations", [])):
        reasons.append("Truncated impact graph requires full test pool")
    if base_collection.get("status") != "completed" or base_collection.get("environment_hash") != collection.get(
        "environment_hash"
    ):
        reasons.append("Base collection or matching environment unavailable")
    base_symbols = {symbol.symbol_id: symbol for symbol in base.symbols}
    mappings = {row["head_id"]: row["base_id"] for row in report.get("symbol_mappings", [])}
    targets = {}
    for impact in report.get("impacts", []):
        symbol = impact["symbol"]
        sid = symbol["symbol_id"] if impact["side"] == "base" else mappings.get(symbol["symbol_id"])
        if sid not in base_symbols:
            reasons.append("New or unmapped impact lacks base coverage")
            continue
        if symbol["kind"] == "Module" and impact.get("change_type") != "potential_caller":
            reasons.append("Module initialization change requires full test pool")
        targets[sid] = max(targets.get(sid, 0), 1 / (1 + impact.get("distance", 0)))
    expected = binding(base, base_collection.get("environment_hash"), base_collection.get("test_suite_hash"))
    records = [
        row
        for row in coverage_records
        if row.get("status") == "valid"
        and validity(row, expected)["status"] == "valid"
        and row.get("phase") == "call"
        and row.get("nodeid") in pool
        and row.get("nodeid") in base_collection.get("nodeids", [])
    ]
    covered, evidence_ids = {}, []
    for row in records:
        hits = [
            sid
            for sid in targets
            if base_symbols[sid].path == row["path"]
            and any(base_symbols[sid].start <= line <= base_symbols[sid].end for line in row["lines"])
        ]
        if hits:
            covered.setdefault(row["nodeid"], set()).update(hits)
            evidence_ids.append(row["evidence_id"])
    if not targets:
        reasons.append("No sufficiently mapped impact targets")
    selection = select_tests(pool, targets, covered, budget=test_seconds, fallback_reasons=reasons)
    if selection["uncovered"] and selection["strategy"] != "all":
        selection = select_tests(
            pool,
            targets,
            covered,
            fallback_reasons=["Base coverage leaves impact targets uncovered; full fallback"],
        )
    changed_tests = {
        node for node in pool if any(node.split("::")[0] == change["path"] for change in report.get("changes", []))
    }
    selection["nodeids"] = sorted(
        set(selection["nodeids"]) | changed_tests | (set(pool) - set(base_collection.get("nodeids", [])))
    )
    selection.update(
        coverage_source_snapshot=base.snapshot_id,
        coverage_evidence_ids=sorted(set(evidence_ids)),
        coverage_use="base recommendation only; head behavior remains unverified until execution",
    )
    return selection
