"""Snapshot-bound diff windows for investigation context, not new parser rules."""

from collections import defaultdict
from itertools import islice
from pathlib import Path

from reposcope.models import digest
from reposcope.retrieval.search import tokenize

STOP_WORDS = set(
    "investigate change changes python source evidence test tests behavior behavioral fix described explain affected actual with this the and from that what unverified remains state callers potential snapshot bound".split()
)


def ranked_hunks(snapshots, report):
    """Lexical context ranking over existing symbols; not semantic truth or graph edges."""
    terms = set(tokenize(report.get("question", ""))) - STOP_WORDS
    by_path = {}
    for side, snap in snapshots.items():
        lookup = defaultdict(list)
        for symbol in snap.symbols:
            lookup[symbol.path].append(symbol)
        by_path[side] = lookup
    rows = []
    lines_cache = {}
    for change in report.get("changes", []):
        for index, hunk in enumerate(change["hunks"]):
            owners, text_terms, callable_owner = set(), set(), False
            for side, prefix, path in (("base", "old", change["old_path"]), ("head", "new", change["path"])):
                key = (side, path)
                if key not in lines_cache:
                    lines_cache[key] = snapshots[side].files.get(path, "").splitlines()
                start, count = hunk[prefix + "_start"], hunk[prefix + "_count"]
                if not count:
                    continue
                end = start + count - 1
                text_terms.update(tokenize("\n".join(lines_cache[key][max(0, start - 1) : end])))
                candidates = [s for s in by_path[side][path] if s.kind != "Module" and s.start <= start <= s.end]
                if candidates:
                    owner = min(candidates, key=lambda s: (s.end - s.start, s.qualname))
                    owners.add(owner.qualname)
                    callable_owner |= owner.kind in {"Function", "TestCase"}
            owner_matches = len(terms.intersection(tokenize(" ".join(owners))))
            lexical = 2 * owner_matches + len(terms.intersection(text_terms))
            category = (
                2
                if not change["path"].endswith(".py")
                else 1
                if any(p in {"test", "tests", "testing"} for p in Path(change["path"]).parts[:-1])
                or Path(change["path"]).name.startswith("test_")
                else 0
            )
            priority = (
                category,
                -lexical,
                -int(callable_owner),
                -max(hunk["old_count"], hunk["new_count"]),
                change["path"],
                index,
            )
            rows.append((priority, change, index, hunk, sorted(owners)))
    return sorted(rows, key=lambda row: row[0])


def cached_changes(journal, report):
    key = (
        report["run_id"],
        report["base"]["snapshot_id"],
        report["head"]["snapshot_id"],
        report["patch_hash"],
        report.get("question", ""),
    )
    cached = getattr(journal, "_change_context_cache", None)
    if cached is not None and cached[0] == key:
        return cached[1]
    entries = []
    for pair in islice(change_windows(journal.store, report), 64):
        artifact_id = journal.artifact(report["run_id"], {"run_id": report["run_id"], "change_window": pair})
        entries.append((pair, artifact_id))
    journal._change_context_cache = (key, entries)
    return entries


def grouped_hunks(rows):
    """Coalesce overlapping context windows without inventing changed ranges."""
    groups = []
    buckets = defaultdict(list)
    for priority, change, index, hunk, owners in rows:
        buckets[(change["old_path"], change["path"], tuple(owners))].append((priority, change, index, hunk, owners))
    for members in buckets.values():
        current = None
        for row in sorted(members, key=lambda item: item[2]):
            if current is not None:
                merge = True
                for side in ("old", "new"):
                    spans = [
                        (max(1, h[side + "_start"]), max(1, h[side + "_start"]) + max(1, h[side + "_count"]) - 1)
                        for h in current["hunks"]
                    ]
                    low, high = min(a for a, _ in spans), max(b for _, b in spans)
                    start = max(1, row[3][side + "_start"])
                    end = start + max(1, row[3][side + "_count"]) - 1
                    merge &= start - 6 <= high + 6 and low - 6 <= end + 6
                    merge &= max(high, end) - min(low, start) + 13 <= 80
                if merge:
                    current["hunks"].append(row[3])
                    current["indices"].append(row[2])
                    current["priority"] = min(current["priority"], row[0])
                    continue
            current = {"priority": row[0], "change": row[1], "indices": [row[2]], "hunks": [row[3]], "owners": row[4]}
            groups.append(current)
    return sorted(groups, key=lambda item: item["priority"])


def change_windows(store, report):
    """Yield complete hunk windows in source-first order, with explicit excerpt scope.

    Zero-length diff sides are insertion/deletion anchors, never evidence that the
    whole symbol is absent. Missing files remain explicitly unavailable. Text
    files retained in the snapshot can be cited even when they have no AST nodes.
    """
    snapshots = {side: store.snapshot(report[side]["snapshot_id"]) for side in ("base", "head")}
    for group in grouped_hunks(ranked_hunks(snapshots, report)):
        change, hunks = group["change"], group["hunks"]
        pair = {
            "path": change["path"],
            "old_path": change["old_path"],
            "hunk_index": group["indices"][0],
            "owners": group["owners"],
            "ranges": hunks[0],
            "source_scope": "diff hunk plus up to 6 context lines; excerpt, not a complete symbol",
        }
        if len(hunks) > 1:
            pair.update(
                hunk_indices=group["indices"],
                hunk_ranges=hunks,
                source_scope="Snapshot excerpt; hunk_ranges list changes; intervening lines are context, not changes.",
            )
        for side, prefix, path in (("base", "old", change["old_path"]), ("head", "new", change["path"])):
            snap = snapshots[side]
            lines = snap.files.get(path, "").splitlines()
            if not lines:
                pair[side] = {"status": "source_unavailable", "snapshot_id": snap.snapshot_id}
                continue
            if any(
                h[prefix + "_count"]
                and not 1 <= h[prefix + "_start"] <= h[prefix + "_start"] + h[prefix + "_count"] - 1 <= len(lines)
                for h in hunks
            ):
                pair[side] = {"status": "range_unavailable", "snapshot_id": snap.snapshot_id}
                continue
            anchors = [min(len(lines), max(1, h[prefix + "_start"])) for h in hunks]
            start = max(1, min(anchors) - 6)
            end = min(
                len(lines),
                max(anchor + max(1, h[prefix + "_count"]) - 1 for anchor, h in zip(anchors, hunks, strict=True)) + 6,
            )
            source = "\n".join(lines[start - 1 : end])
            evidence = {
                "snapshot_id": snap.snapshot_id,
                "path": path,
                "start": start,
                "end": end,
                "source": source,
                "content_hash": digest(source),
            }
            eid = digest(evidence)
            store.put("evidence", eid, evidence)
            pair[side] = {"evidence_id": eid, **evidence}
        yield pair
