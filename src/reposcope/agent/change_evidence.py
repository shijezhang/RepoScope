"""Snapshot-bound diff windows for investigation context, not new parser rules."""

import ast
import textwrap
from collections import defaultdict
from copy import deepcopy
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
    syntax_cache = {}
    for change in report.get("changes", []):
        for index, hunk in enumerate(change["hunks"]):
            owners, text_terms, callable_owner = set(), set(), False
            owner_syntax = []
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
                    callable_owner |= owner.kind in {"Function", "Method", "TestCase"}
                    if (
                        owner.kind in {"Function", "Method", "TestCase"}
                        and end <= owner.end
                        and owner.end - owner.start < 120
                    ):
                        syntax_key = (side, owner.symbol_id)
                        if syntax_key not in syntax_cache:
                            try:
                                source = "\n".join(lines_cache[key][owner.start - 1 : owner.end])
                                syntax_cache[syntax_key] = ast.dump(
                                    ast.parse(textwrap.dedent(source)), include_attributes=False
                                )
                            except (SyntaxError, RecursionError):
                                syntax_cache[syntax_key] = None
                        owner_syntax.append(syntax_cache[syntax_key])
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
                # A comment-only edit in a known callable must not outrank a
                # real syntax change solely because its name matches the question.
                int(len(owner_syntax) == 2 and owner_syntax[0] is not None and owner_syntax[0] == owner_syntax[1]),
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


def bounded_window(store, report, pair):
    """Fallback to the original six-line windows; expanded artifact stays readable."""
    result = deepcopy(pair)
    ranges = pair.get("hunk_ranges", [pair["ranges"]])
    for side, prefix in (("base", "old"), ("head", "new")):
        value = result[side]
        if "source" not in value:
            continue
        snap = store.snapshot(report[side]["snapshot_id"])
        lines = snap.files[value["path"]].splitlines()
        anchors = [min(len(lines), max(1, h[prefix + "_start"])) for h in ranges]
        start = max(1, min(anchors) - 6)
        end = min(
            len(lines), max(a + max(1, h[prefix + "_count"]) - 1 for a, h in zip(anchors, ranges, strict=True)) + 6
        )
        source = "\n".join(lines[start - 1 : end])
        evidence = {
            "snapshot_id": snap.snapshot_id,
            "path": value["path"],
            "start": start,
            "end": end,
            "source": source,
            "content_hash": digest(source),
        }
        eid = digest(evidence)
        store.put("evidence", eid, evidence)
        result[side] = {"evidence_id": eid, **evidence}
    result["source_scope"] = "Bounded diff excerpt; expanded source remains in the stored result."
    return result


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
    statement_cache = {}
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
            owners = [
                s
                for s in snap.symbols
                if s.path == path
                and s.qualname in group["owners"]
                and s.kind in {"Function", "Method", "TestCase"}
                and all(
                    h[prefix + "_count"]
                    and s.start <= h[prefix + "_start"] <= h[prefix + "_start"] + h[prefix + "_count"] - 1 <= s.end
                    for h in hunks
                )
            ]
            expanded_owner = None
            expanded_statement = None
            if len(owners) == 1 and owners[0].end - owners[0].start < 60:
                low, high = min(start, owners[0].start), max(end, owners[0].end)
                expanded = "\n".join(lines[low - 1 : high])
                if (low, high) != (start, end) and len(expanded.encode("utf-8")) <= 6000:
                    start, end, source = low, high, expanded
                    expanded_owner = owners[0].qualname
            if not expanded_owner and all(h[prefix + "_count"] for h in hunks):
                key = (side, path)
                if key not in statement_cache:
                    try:
                        tree = ast.parse(snap.files[path], feature_version=(3, 12))
                        statement_cache[key] = [
                            n
                            for n in ast.walk(tree)
                            if isinstance(n, (ast.stmt, ast.Call))
                            and hasattr(n, "end_lineno")
                            and n.end_lineno is not None
                            and n.end_lineno - n.lineno < 60
                        ]
                    except (SyntaxError, RecursionError):
                        statement_cache[key] = []
                candidates = [
                    n
                    for n in statement_cache[key]
                    if all(
                        n.lineno
                        <= h[prefix + "_start"]
                        <= h[prefix + "_start"] + h[prefix + "_count"] - 1
                        <= n.end_lineno
                        for h in hunks
                    )
                ]
                if candidates:
                    node = min(candidates, key=lambda n: (n.end_lineno - n.lineno, -n.lineno))
                    low, high = min(start, node.lineno), max(end, node.end_lineno)
                    expanded = "\n".join(lines[low - 1 : high])
                    if (low, high) != (start, end) and len(expanded.encode("utf-8")) <= 6000:
                        start, end, source = low, high, expanded
                        expanded_statement = {"kind": type(node).__name__, "start": node.lineno, "end": node.end_lineno}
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
            if expanded_owner:
                pair["source_scope"] = (
                    "Diff windows with optional complete_owner expansions; hunk ranges identify changes only."
                )
                pair[side]["complete_owner"] = expanded_owner
                pair[side]["source_scope"] = (
                    "Complete parser symbol span plus adjacent context; decorators/imports may be outside. Hunk ranges identify changes."
                )
            elif expanded_statement:
                pair["source_scope"] = (
                    "Diff windows with complete statement spans where bounded; hunk ranges identify changes only."
                )
                pair[side]["complete_statement"] = expanded_statement
                pair[side]["source_scope"] = (
                    "Complete statement/call plus adjacent context, not the whole surrounding callable."
                )
        yield pair
