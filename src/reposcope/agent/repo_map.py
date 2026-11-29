"""Question-relevant repository map using the existing immutable symbol graph."""

from collections import Counter

from reposcope.retrieval.search import tokenize


def repo_map(store, report, limit=16):
    terms = set(tokenize(report.get("question", "")))
    changed = {item["symbol"]["symbol_id"] for item in report.get("impacts", [])}
    rows = []
    for side in ("base", "head"):
        snap = store.snapshot(report[side]["snapshot_id"])
        degree = Counter(edge.target_id for edge in snap.relations)
        for symbol in snap.symbols:
            lexical = len(terms.intersection(tokenize(symbol.path + " " + symbol.qualname + " " + symbol.signature)))
            priority = lexical * 10 + (5 if symbol.symbol_id in changed else 0) + min(degree[symbol.symbol_id], 5)
            if priority:
                rows.append(
                    {
                        "side": side,
                        "snapshot_id": snap.snapshot_id,
                        "symbol_id": symbol.symbol_id,
                        "path": symbol.path,
                        "qualname": symbol.qualname,
                        "signature": symbol.signature,
                        "priority": priority,
                        "evidence_id": store.evidence(snap, symbol),
                    }
                )
    return sorted(rows, key=lambda row: (-row["priority"], row["side"], row["path"], row["symbol_id"]))[:limit]
