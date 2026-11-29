"""Canonical immutable source evidence.

Every report or investigation citation binds a snapshot path, an inclusive line
range, the exact source text and its content hash. This module owns that record
shape and its identity so callers cannot drift on range checks or hashing.
"""

from reposcope.config import RepoScopeError
from reposcope.models import digest

SOURCE_FIELDS = ("snapshot_id", "path", "start", "end", "content_hash", "source")


def source_lines(snapshot, path):
    return snapshot.source_lines(path)


def source_text(snapshot, path, start, end):
    """Return the exact text for an inclusive range, or reject an unbound range."""
    lines = source_lines(snapshot, path)
    if path not in snapshot.files or not 1 <= start <= end <= max(1, len(lines)):
        raise RepoScopeError("invalid_evidence", "Source range mismatch")
    return "\n".join(lines[start - 1 : end])


def build(snapshot, path, start, end, *, source=None):
    """Build a content-addressed evidence record; never reuse a stale hash."""
    value = {
        "snapshot_id": snapshot.snapshot_id,
        "path": path,
        "start": start,
        "end": end,
        "source": source_text(snapshot, path, start, end) if source is None else source,
    }
    value["content_hash"] = digest(value["source"])
    return value


def identity(value):
    return digest(value)


def put(store, value):
    evidence_id = identity(value)
    store.put("evidence", evidence_id, value)
    return evidence_id


def build_and_put(store, snapshot, path, start, end, *, source=None):
    value = build(snapshot, path, start, end, source=source)
    return put(store, value), value


def load(store, evidence_id):
    value = store.get("evidence", evidence_id)
    if identity(value) != evidence_id:
        raise RepoScopeError("invalid_evidence", "Evidence identity hash mismatch")
    return value


def validate(store, evidence_id, allowed_snapshot_ids, snapshots=None):
    """Load and verify identity, snapshot scope, range and source content.

    ``snapshots`` may preload the allowed snapshot objects to avoid repeated loads.
    """
    value = load(store, evidence_id)
    if value["snapshot_id"] not in allowed_snapshot_ids:
        raise RepoScopeError("invalid_evidence", "Evidence belongs to another snapshot")
    snapshot = (snapshots or {}).get(value["snapshot_id"]) or store.snapshot(value["snapshot_id"])
    source = source_text(snapshot, value["path"], value["start"], value["end"])
    if source != value["source"] or digest(source) != value["content_hash"]:
        raise RepoScopeError("invalid_evidence", "Source content hash mismatch")
    return value
