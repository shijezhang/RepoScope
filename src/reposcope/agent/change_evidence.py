"""Snapshot-bound diff windows for investigation context, not new parser rules."""

from reposcope.models import digest


def change_windows(store, report):
    """Yield complete hunk windows in source-first order, with explicit excerpt scope.

    Zero-length diff sides are insertion/deletion anchors, never evidence that the
    whole symbol is absent. Missing files remain explicitly unavailable. Text
    files retained in the snapshot can be cited even when they have no AST nodes.
    """
    snapshots = {side: store.snapshot(report[side]["snapshot_id"]) for side in ("base", "head")}
    changes = sorted(
        report.get("changes", []),
        key=lambda change: (
            not change["path"].endswith(".py"),
            change["path"].startswith(("tests/", "test_")),
            change["path"],
        ),
    )
    for change in changes:
        for index, hunk in enumerate(change["hunks"]):
            pair = {
                "path": change["path"],
                "old_path": change["old_path"],
                "hunk_index": index,
                "ranges": hunk,
                "source_scope": "diff hunk plus up to 3 context lines; excerpt, not a complete symbol",
            }
            for side, prefix, path in (("base", "old", change["old_path"]), ("head", "new", change["path"])):
                snap = snapshots[side]
                lines = snap.files.get(path, "").splitlines()
                if not lines:
                    pair[side] = {"status": "source_unavailable", "snapshot_id": snap.snapshot_id}
                    continue
                changed_start, count = hunk[prefix + "_start"], hunk[prefix + "_count"]
                if count and not 1 <= changed_start <= changed_start + count - 1 <= len(lines):
                    pair[side] = {"status": "range_unavailable", "snapshot_id": snap.snapshot_id}
                    continue
                anchor = min(len(lines), max(1, changed_start))
                start, end = max(1, anchor - 3), min(len(lines), anchor + max(1, count) - 1 + 3)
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
