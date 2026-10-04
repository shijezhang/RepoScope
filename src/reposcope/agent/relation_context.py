"""Roles derived only from returned static edges; never new graph relationships."""

from collections import Counter

from reposcope.config import RepoScopeError
from reposcope.models import digest

UNRESOLVED_SCOPE = "Source-local unresolved expressions, not callers of the query. Literal names are not interchangeable; runtime targets remain unresolved."


def unresolved_source(store, snapshot, row):
    """Attach a literal source line to an existing parser diagnostic, without resolving it."""
    lines = snapshot.files.get(row.get("path"), "").splitlines()
    line = row.get("line")
    if type(line) is not int or not 1 <= line <= len(lines):
        return {**row, "source_body_omitted": True}
    source = lines[line - 1]
    evidence = {
        "snapshot_id": snapshot.snapshot_id,
        "path": row["path"],
        "start": line,
        "end": line,
        "source": source,
        "content_hash": digest(source),
    }
    eid = digest(evidence)
    store.put("evidence", eid, evidence)
    return {**row, "source_excerpt": {"evidence_id": eid, **evidence}}


def call_neighbors(edges, query, source_refs):
    """Join only query-matching CALLS to existing source references, not rankings."""
    direction = query["direction"]
    if direction not in {"incoming", "outgoing"}:
        raise RepoScopeError("invalid_tool_result", "Unknown neighbor direction")
    anchor, other = ("target_id", "source_id") if direction == "incoming" else ("source_id", "target_id")
    by_id = {ref["symbol_id"]: ref for ref in source_refs}
    result = []
    for index, edge in enumerate(edges):
        if edge[anchor] != query["symbol_id"]:
            raise RepoScopeError("invalid_tool_result", "Neighbor edge does not match its query")
        if edge["relation_type"] != "CALLS":
            continue
        sid = edge[other]
        row = {"symbol_id": sid, "resolution": edge.get("resolution", "unknown"), "edge_index": index}
        ref = by_id.get(sid)
        if ref is None:
            row["source_reference_omitted"] = True
        else:
            if query.get("snapshot_id") is not None and ref.get("snapshot_id") != query["snapshot_id"]:
                raise RepoScopeError("invalid_tool_result", "Neighbor reference belongs to another snapshot")
            if "path" in ref and "qualname" in ref:
                row["label"] = ref["path"] + ":" + (ref["qualname"] or "<module>")
            row["evidence_id"] = ref["evidence_id"]
        result.append(row)
    return result


def neighbor_summary(edges, direction, *, scope, edges_omitted):
    calls = Counter(e.get("resolution", "unknown") for e in edges if e["relation_type"] == "CALLS")
    others = Counter(e["relation_type"] for e in edges if e["relation_type"] != "CALLS")
    return {
        "call_role": "callers" if direction == "incoming" else "callees",
        "scope": scope,
        "call_counts": {kind: calls[kind] for kind in ("resolved", "candidate", "unknown")},
        "non_call_counts": dict(sorted(others.items())),
        "edges_omitted": bool(edges_omitted),
        "meaning": "Only this query's symbol/version/direction; non-CALLS are not calls. Missing CALLS is not proof of runtime absence.",
    }
