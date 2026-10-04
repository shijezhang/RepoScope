"""Validate explicit static CALLS references, not the truth of free-form prose."""

import json
import sqlite3

from reposcope.config import RepoScopeError
from reposcope.models import digest


def observed_neighbors(store, report, reference):
    def reject():
        raise RepoScopeError("invalid_relation_reference", "Reference must select an observed CALLS edge in this run")

    try:
        with store.connect() as db:
            state = db.execute("SELECT data FROM agent_runs WHERE run_id=?", (report["run_id"],)).fetchone()
            artifact = db.execute(
                "SELECT data FROM agent_artifacts WHERE run_id=? AND artifact_id=?",
                (report["run_id"], reference.artifact_id),
            ).fetchone()
    except sqlite3.OperationalError:
        reject()
    if state is None or artifact is None:
        reject()
    data = json.loads(artifact[0])
    history = json.loads(state[0]).get("history", [])
    receipts = [
        row
        for row in history
        if row["tool"] == "get_neighbors"
        and row["result"]["status"] in {"ok", "cached"}
        and row["result"].get("artifact_id") == reference.artifact_id
    ]
    if not receipts or not isinstance(data, dict) or digest(data) != reference.artifact_id:
        reject()
    query = data.get("neighbor_query", {})
    if query.get("snapshot_id") not in {report[s]["snapshot_id"] for s in ("base", "head")}:
        reject()
    if query.get("direction") not in {"incoming", "outgoing"}:
        reject()
    if not any(
        row["arguments"].get("snapshot_id") == query["snapshot_id"]
        and row["arguments"].get("symbol_id") == query.get("symbol_id")
        and row["arguments"].get("direction", "incoming") == query["direction"]
        and digest(row["result"].get("data")) == reference.artifact_id
        for row in receipts
    ):
        reject()
    snap = store.snapshot(query["snapshot_id"])
    symbols = {s.symbol_id: s for s in snap.symbols}
    if query.get("symbol_id") not in symbols:
        reject()
    edges = data.get("relations", [])
    known = {digest(e.model_dump()) for e in snap.relations}
    anchor = "target_id" if query["direction"] == "incoming" else "source_id"
    if any(digest(e) not in known or e[anchor] != query["symbol_id"] for e in edges):
        reject()
    return data, snap


def query_observation(store, report, reference):
    try:
        data, snap = observed_neighbors(store, report, reference)
    except RepoScopeError as exc:
        raise RepoScopeError(
            "invalid_query_reference", "Query reference must identify an observed neighbor query in this run"
        ) from exc
    query = data["neighbor_query"]
    symbol = next(s for s in snap.symbols if s.symbol_id == query["symbol_id"])
    calls = [e for e in data["relations"] if e["relation_type"] == "CALLS"]
    return {
        **reference.model_dump(),
        "snapshot_id": snap.snapshot_id,
        "sides": [s for s in ("base", "head") if report[s]["snapshot_id"] == snap.snapshot_id],
        "symbol_id": symbol.symbol_id,
        "label": symbol.path + ":" + (symbol.qualname or "<module>"),
        "direction": query["direction"],
        "returned_call_counts": {
            kind: sum(e.get("resolution", "unknown") == kind for e in calls)
            for kind in ("resolved", "candidate", "unknown")
        },
        "truncated": bool(data.get("truncated")),
        "meaning": "Recorded query scope/results only, never proof of no runtime callers or of claim text.",
    }


def relation_observation(store, report, reference):
    data, snap = observed_neighbors(store, report, reference)
    query = data["neighbor_query"]
    edges = data.get("relations", [])

    def reject():
        raise RepoScopeError("invalid_relation_reference", "Reference must select an observed CALLS edge in this run")

    if reference.edge_index >= len(edges):
        reject()
    edge = edges[reference.edge_index]
    snap = store.snapshot(query["snapshot_id"])
    if edge.get("relation_type") != "CALLS" or digest(edge) not in {digest(e.model_dump()) for e in snap.relations}:
        reject()
    anchor = "target_id" if query["direction"] == "incoming" else "source_id"
    if edge[anchor] != query["symbol_id"]:
        reject()
    symbols = {s.symbol_id: s for s in snap.symbols}
    endpoints = {}
    for role, field in (("caller", "source_id"), ("callee", "target_id")):
        if edge[field] not in symbols:
            reject()
        symbol = symbols[edge[field]]
        endpoints[role] = {"symbol_id": symbol.symbol_id, "label": symbol.path + ":" + (symbol.qualname or "<module>")}
    return {
        **reference.model_dump(),
        "snapshot_id": snap.snapshot_id,
        "sides": [s for s in ("base", "head") if report[s]["snapshot_id"] == snap.snapshot_id],
        "query_symbol_id": query["symbol_id"],
        "direction": query["direction"],
        **endpoints,
        "resolution": edge.get("resolution", "unknown"),
        "meaning": "Observed static CALLS only; does not validate claim text, runtime behavior or absence of other callers.",
    }
