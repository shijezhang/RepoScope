"""Budgeted source coverage for review, using existing snapshots and graph only."""

from copy import deepcopy

from reposcope.agent.verifier import validate_evidence
from reposcope.evidence import source_text


class ReviewSources:
    """Merge overlapping source bodies while keeping exact, reconstructible IDs."""

    def __init__(self, store, report):
        self.store, self.report = store, report
        self.values = {}
        self.snapshots = {side: store.snapshot(report[side]["snapshot_id"]) for side in ("base", "head")}

    def add(self, evidence_id):
        if evidence_id not in self.values:
            self.values[evidence_id] = validate_evidence(self.store, self.report, evidence_id)

    def records(self):
        groups = []
        for eid, value in sorted(
            self.values.items(),
            key=lambda item: (item[1]["snapshot_id"], item[1]["path"], item[1]["start"], item[1]["end"], item[0]),
        ):
            if (
                groups
                and groups[-1][0][1]["snapshot_id"] == value["snapshot_id"]
                and groups[-1][0][1]["path"] == value["path"]
                and value["start"] <= max(v["end"] for _, v in groups[-1]) + 1
            ):
                groups[-1].append((eid, value))
            else:
                groups.append([(eid, value)])
        snapshots = {s.snapshot_id: s for s in self.snapshots.values()}
        records = []
        for group in groups:
            first = group[0][1]
            start, end = min(v["start"] for _, v in group), max(v["end"] for _, v in group)
            source = source_text(snapshots[first["snapshot_id"]], first["path"], start, end)
            views = []
            for eid, value in group:
                # A view is citeable only when its entire original body occurs in this request.
                assert (
                    "\n".join(source.split("\n")[value["start"] - start : value["end"] - start + 1]) == value["source"]
                )
                views.append(
                    {
                        "evidence_id": eid,
                        "start": value["start"],
                        "end": value["end"],
                    }
                )
            records.append(
                {
                    "snapshot_id": first["snapshot_id"],
                    "path": first["path"],
                    "start": start,
                    "end": end,
                    "source": source,
                    "evidence_views": views,
                }
            )
        return records

    def supplement_groups(self, cited_ids):
        """Whole cited owners and bounded impact modules, with version-specific bodies.

        These are navigation candidates, not new graph edges or factual conclusions.
        In particular an unchanged import can be read without inventing a Head edge
        to a deleted symbol. Large modules are omitted as whole units.
        """
        requested = set(cited_ids)
        owners = []
        for side, snap in self.snapshots.items():
            for eid in cited_ids:
                value = validate_evidence(self.store, self.report, eid)
                if value["snapshot_id"] != snap.snapshot_id:
                    continue
                matches = [
                    s
                    for s in snap.symbols
                    if s.path == value["path"]
                    and s.kind != "Module"
                    and s.start <= value["start"] <= value["end"] <= s.end
                ]
                if matches:
                    smallest = min(s.end - s.start for s in matches)
                    exact = [s for s in matches if s.end - s.start == smallest]
                    if len(exact) == 1:
                        owners.append((exact[0].path, exact[0].qualname, exact[0].kind))
        candidates = []
        for path, qualname, kind in dict.fromkeys(owners):
            group = []
            for snap in self.snapshots.values():
                matches = [s for s in snap.symbols if (s.path, s.qualname, s.kind) == (path, qualname, kind)]
                if len(matches) == 1:
                    group.append(self.store.evidence(snap, matches[0]))
            if group:
                candidates.append(group)
        # Prefer modules already cited or appearing as a caller/importer in the existing graph.
        impacted = sorted(
            self.report.get("impacts", []),
            key=lambda row: (
                row["evidence_id"] not in requested,
                row["distance"] == 0,
                row["distance"],
                row["symbol"]["path"],
            ),
        )
        paths = list(
            dict.fromkeys(
                [self.store.get("evidence", eid)["path"] for eid in cited_ids]
                + [row["symbol"]["path"] for row in impacted]
            )
        )
        for path in paths[:12]:
            group = []
            for snap in self.snapshots.values():
                matches = [s for s in snap.symbols if s.path == path and s.kind == "Module" and s.end - s.start < 80]
                if len(matches) == 1:
                    group.append(self.store.evidence(snap, matches[0]))
            if group:
                candidates.append(group)
        seen = set()
        for group in candidates:
            key = tuple(group)
            if key not in seen:
                seen.add(key)
                yield group

    def snapshot(self):
        return deepcopy(self.values)
