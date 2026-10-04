"""Roles derived only from returned static edges; never new graph relationships."""

from collections import Counter


def neighbor_summary(edges, direction, *, scope, edges_omitted):
    calls = Counter(e.get("resolution", "unknown") for e in edges if e["relation_type"] == "CALLS")
    others = Counter(e["relation_type"] for e in edges if e["relation_type"] != "CALLS")
    return {
        "call_role": "callers" if direction == "incoming" else "callees",
        "scope": scope,
        "call_counts": {kind: calls[kind] for kind in ("resolved", "candidate", "unknown")},
        "non_call_counts": dict(sorted(others.items())),
        "edges_omitted": bool(edges_omitted),
        "meaning": "CONTAINS/IMPORTS/INHERITS are not CALLS; missing CALLS is not proof of no callers/callees.",
    }
