"""Freeze retrieval identity once; never follow a mutable publication pointer mid-run."""

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time

from reposcope.config import RepoScopeError
from reposcope.evidence import build as build_evidence
from reposcope.evidence import put as put_evidence
from reposcope.models import digest
from reposcope.retrieval.publication import search_published
from reposcope.retrieval.search import Search


def freeze_retrieval(store, report, profile="basic"):
    binding = {"profile": profile, "mode": "basic", "snapshots": {}, "models": None, "limitations": []}
    configuration = {}
    if profile != "basic":
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", profile):
            raise RepoScopeError("invalid_profile", "Invalid retrieval profile identifier")
        path = store.settings.home / "retrieval-profiles" / (profile + ".json")
        try:
            configuration = json.loads(path.read_text())
            if configuration.get("mode") != "strong" or not isinstance(configuration.get("models"), dict):
                raise ValueError("Expected strong profile and pinned model manifest")
        except (OSError, ValueError, AttributeError) as exc:
            raise RepoScopeError("retrieval_profile_unavailable", "Server retrieval profile is unavailable") from exc
        binding.update(mode="strong", models=configuration["models"], configuration_hash=digest(configuration))
    for side in ("base", "head"):
        sid = report[side]["snapshot_id"]
        publication = None
        if configuration:
            with store.connect() as db:
                records = [
                    json.loads(row[0]) for row in db.execute("SELECT data FROM index_publications ORDER BY rowid DESC")
                ]
            publication = next(
                (
                    record
                    for record in records
                    if record["repo_id"] == report["repo_id"]
                    and record["profile"] == configuration.get("publication_profile", profile)
                    and record["snapshot"]["snapshot_id"] == sid
                    and record["model_configuration_hash"] == digest(configuration["models"])
                ),
                None,
            )
            if publication is None:
                binding["limitations"].append(
                    f"{side}: no complete matching published strong index; using basic retrieval"
                )
        binding["snapshots"][sid] = {
            "side": side,
            "publication_id": publication["publication_id"] if publication else None,
            "publication_profile": publication["profile"] if publication else None,
        }
    return binding


class FrozenRetrieval:
    def __init__(self, store, report, binding):
        self.store, self.report, self.binding = store, report, binding
        self.engines = {}

    def query(self, tool, args, *, deadline=None, cancelled=lambda: False):
        if args.snapshot_id not in self.binding["snapshots"]:
            raise RepoScopeError("invalid_snapshot", "Retrieval requested another snapshot")
        snap = self.store.snapshot(args.snapshot_id)
        engine = self.engines.setdefault(args.snapshot_id, Search(snap))
        sparse = engine.query(args.query, args.limit)
        exact = [hit for hit in sparse if "identifier" in hit["sources"]]
        bound = self.binding["snapshots"][args.snapshot_id]
        meta = {
            "mode": "identifier" if exact else "basic",
            "side": bound["side"],
            "snapshot_id": snap.snapshot_id,
            "publication_id": None,
            "query": args.query,
            "limitations": [],
        }
        if tool == "find_symbol":
            hits = exact
        elif exact:
            hits = exact
        elif bound["publication_id"]:
            if deadline is not None:
                return self._bounded_query(tool, args, deadline, cancelled)
            try:
                result = search_published(
                    self.store,
                    snap.repo_id,
                    args.query,
                    bound["publication_profile"],
                    self.binding["models"],
                    args.limit,
                    publication_id=bound["publication_id"],
                )
                hits = result["hits"]
                meta.update(mode="strong", publication_id=result["publication_id"], corpus_state=result["state"])
                if result["state"] != "ready":
                    meta["limitations"].append("Strong corpus is partial; using basic retrieval")
                    hits, meta["mode"] = sparse, "basic-fallback"
            except RepoScopeError as exc:
                hits = sparse
                meta.update(mode="basic-fallback", limitations=[exc.code])
        else:
            hits = sparse
            if self.binding["mode"] == "strong":
                meta["limitations"].append("No frozen complete strong index for this snapshot")
        symbols = {symbol.symbol_id: symbol for symbol in snap.symbols}
        for hit in hits:
            if hit.get("chunk"):
                chunk = hit["chunk"]
                # Preserve the retrieved complete chunk, not a potentially oversized parent declaration.
                record = build_evidence(snap, chunk["path"], chunk["start"], chunk["end"])
                if record["content_hash"] != chunk["content_hash"]:
                    raise RepoScopeError("invalid_tool_result", "Chunk evidence differs from its snapshot")
                hit["evidence_id"] = put_evidence(self.store, record)
            else:
                hit["evidence_id"] = self.store.evidence(snap, symbols[hit["symbol"]["symbol_id"]])
        return {"hits": hits, "retrieval": meta, "truncated": len(hits) == args.limit}

    def _bounded_query(self, tool, args, deadline, cancelled):
        request = {
            "home": str(self.store.settings.home),
            "report": self.report,
            "binding": self.binding,
            "tool": tool,
            "arguments": args.model_dump(),
        }
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", prefix="retrieval-request-", dir=self.store.settings.home, delete=False
        ) as request_file:
            json.dump(request, request_file)
            request_path = request_file.name
        process = subprocess.Popen(
            [sys.executable, "-m", "reposcope.agent.retrieval_worker", request_path],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            while True:
                if cancelled() or time.monotonic() >= deadline:
                    raise RepoScopeError("cancelled" if cancelled() else "tool_timeout", "Bounded retrieval stopped")
                try:
                    stdout, _ = process.communicate(timeout=min(0.1, max(0.01, deadline - time.monotonic())))
                    break
                except subprocess.TimeoutExpired:
                    pass
            try:
                result = json.loads(stdout)
            except (ValueError, TypeError) as exc:
                raise RepoScopeError(
                    "invalid_tool_result", "Retrieval worker did not return a structured result"
                ) from exc
            if process.returncode or result.get("error_code"):
                raise RepoScopeError(result.get("error_code", "retrieval_worker_failed"), "Retrieval worker failed")
            return result["result"]
        finally:
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    process.communicate(timeout=1)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.communicate(timeout=2)
            os.unlink(request_path)
