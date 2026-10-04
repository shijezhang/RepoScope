"""Snapshot-bound tool implementations shared by legacy and durable runtimes."""

import json
import time
from collections import deque
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from reposcope.agent.contracts import ToolResult
from reposcope.agent.relation_context import UNRESOLVED_SCOPE, call_neighbors, neighbor_summary, unresolved_source
from reposcope.agent.tool_results import validate_tool_result
from reposcope.agent.verifier import validate_evidence
from reposcope.config import RepoScopeError
from reposcope.llm.provider import Provider
from reposcope.models import digest
from reposcope.retrieval.search import Search


class Lookup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    snapshot_id: str
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=10, ge=1, le=30)


class Neighbors(BaseModel):
    model_config = ConfigDict(extra="forbid")
    snapshot_id: str
    symbol_id: str
    direction: Literal["incoming", "outgoing"] = "incoming"
    limit: int = Field(default=20, ge=1, le=50)


class Paths(BaseModel):
    model_config = ConfigDict(extra="forbid")
    snapshot_id: str
    source_id: str
    target_id: str
    max_depth: int = Field(default=6, ge=1, le=8)
    max_nodes: int = Field(default=200, ge=1, le=500)
    limit: int = Field(default=3, ge=1, le=5)


class Candidates(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str


class VerifyRequest(Candidates):
    plan_id: str


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    evidence_id: str


TOOLS = {
    "find_symbol": Lookup,
    "search_code": Lookup,
    "get_neighbors": Neighbors,
    "read_evidence": Evidence,
    "find_paths": Paths,
    "get_test_candidates": Candidates,
    "get_test_result": Candidates,
    "run_tests": VerifyRequest,
}


class ToolExecutor:
    def __init__(self, store, report, provider=None, test_executor=None):
        self.store, self.report, self.provider = store, report, provider or Provider()
        self.allowed = {report["base"]["snapshot_id"], report["head"]["snapshot_id"]}
        self.test_executor = test_executor
        self.test_submitted = False

    def call(self, name, arguments):
        if name not in TOOLS:
            raise RepoScopeError("invalid_tool", "Tool is not registered")
        args = TOOLS[name].model_validate(arguments)
        if name in {"run_tests", "get_test_result"}:
            if args.run_id != self.report["run_id"]:
                raise RepoScopeError("invalid_run", "Tool requested another analysis")
            if name == "run_tests":
                if self.test_executor is None:
                    raise RepoScopeError(
                        "test_execution_not_authorized", "This analysis permits read-only investigation"
                    )
                if args.plan_id != self.report["test_plan"]["plan_id"]:
                    raise RepoScopeError("invalid_plan", "Tool requested another test plan")
                if self.test_submitted:
                    raise RepoScopeError("budget_exceeded", "One base/head validation is allowed per analysis")
                self.test_submitted = True
                try:
                    self.test_executor()
                finally:
                    self.report = self.store.job(self.report["run_id"])["report"] or self.report
            comparisons = [row for row in self.report["executions"] if row.get("kind") == "comparison"]
            latest = comparisons[-1].get("comparison", {}) if comparisons else {}
            findings = [
                row for row in latest.get("tests", []) if row.get("finding") not in {"passed_both", "head_passed"}
            ]
            return {
                "status": self.report["test_plan"]["status"],
                "selected_count": len(self.report["test_plan"]["nodeids"]),
                "comparable": latest.get("comparable", False),
                "findings": findings[:10],
                "findings_truncated": len(findings) > 10,
                "total_test_results": len(latest.get("tests", [])),
            }
        if name == "get_test_candidates":
            if args.run_id != self.report["run_id"]:
                raise RepoScopeError("invalid_run", "Tool requested another analysis")
            plan = dict(self.report["test_plan"])
            for field, maximum in (("nodeids", 20), ("uncovered", 6), ("coverage_evidence_ids", 6)):
                values = plan.get(field, [])
                plan[field] = values[:maximum]
                plan[field + "_total"] = len(values)
                plan[field + "_truncated"] = len(values) > maximum
            plan["collection_required"] = plan["status"] == "collection_required"
            return plan
        if name == "read_evidence":
            return validate_evidence(self.store, self.report, args.evidence_id)
        if args.snapshot_id not in self.allowed:
            raise RepoScopeError("invalid_snapshot", "Tool requested another snapshot")
        snap = self.store.snapshot(args.snapshot_id)
        if name == "find_paths":
            ids = {symbol.symbol_id for symbol in snap.symbols}
            if args.source_id not in ids or args.target_id not in ids:
                raise RepoScopeError("invalid_symbol", "Path endpoints must belong to this snapshot")
            outgoing = {}
            for edge in snap.relations:
                if edge.relation_type in {"CALLS", "IMPORTS", "INHERITS"}:
                    outgoing.setdefault(edge.source_id, []).append(edge.model_dump())
            queue = deque([(args.source_id, [], {args.source_id})])
            found, expanded, truncated = [], 0, False
            while queue and len(found) < args.limit:
                if expanded >= args.max_nodes:
                    truncated = True
                    break
                current, path, seen = queue.popleft()
                expanded += 1
                if current == args.target_id:
                    found.append(path)
                    continue
                neighbors = outgoing.get(current, [])
                if len(path) >= args.max_depth:
                    truncated |= bool(neighbors)
                    continue
                for edge in neighbors:
                    target = edge["target_id"]
                    if target not in seen:
                        queue.append((target, path + [edge], seen | {target}))
            return {"paths": found, "truncated": truncated or bool(queue), "expanded": expanded}
        if name == "get_neighbors":
            if not any(s.symbol_id == args.symbol_id for s in snap.symbols):
                raise RepoScopeError("invalid_symbol", "Unknown snapshot symbol")
            key = "target_id" if args.direction == "incoming" else "source_id"
            all_edges = [e.model_dump() for e in snap.relations if getattr(e, key) == args.symbol_id]
            return {"relations": all_edges[: args.limit], "truncated": len(all_edges) > args.limit}
        hits = Search(snap).query(args.query, args.limit)
        if name == "find_symbol":
            hits = [h for h in hits if args.query in {h["symbol"]["path"], h["symbol"]["qualname"]}]
        by_id = {s.symbol_id: s for s in snap.symbols}
        for hit in hits:
            hit["evidence_id"] = self.store.evidence(snap, by_id[hit["symbol"]["symbol_id"]])
        return hits


DESCRIPTIONS = {
    "find_symbol": "Locate an exact symbol name or file path in a fixed snapshot. Prefer this for identifiers.",
    "search_code": "Search code by a natural-language or lexical query. Results are evidence candidates, not facts.",
    "get_neighbors": "Inspect static CALLS separately from ownership/import/inheritance; not runtime proof.",
    "find_paths": "Find bounded static paths between known symbols. Reachability does not prove behavior.",
    "read_evidence": "Read complete immutable source evidence and verify its content hash.",
    "get_test_candidates": "Read the existing plan. Empty collection_required means not collected, not no tests.",
    "get_test_result": "Read actual executor feedback already present in this analysis.",
    "run_tests": "Request the one fixed-plan base/head validation. Unapproved execution pauses for approval.",
}


class ToolRegistry:
    """Shared validated tool boundary; the runtime owns side-effect intent/authorization."""

    def __init__(self, executor, retrieval=None, max_result_bytes=24000):
        self.executor = executor
        self.retrieval = retrieval
        self.max_result_bytes = max_result_bytes

    def schemas(self, allow_validation=True):
        return {
            name: {**model.model_json_schema(), "description": DESCRIPTIONS[name]}
            for name, model in TOOLS.items()
            if name != "run_tests" or allow_validation
        }

    def validate(self, name, arguments):
        if name not in TOOLS:
            raise RepoScopeError("invalid_tool", "Tool is not registered")
        return TOOLS[name].model_validate(arguments)

    def invoke(self, name, arguments, call_id, *, deadline=None, cancelled=lambda: False):
        started = time.monotonic()
        try:
            args = self.validate(name, arguments)
            if cancelled():
                raise RepoScopeError("cancelled", "Tool cancelled before execution")
            if deadline is not None and started >= deadline:
                raise RepoScopeError("tool_timeout", "Tool deadline exhausted")
            if name in {"find_symbol", "search_code"} and self.retrieval is not None:
                data = self.retrieval.query(name, args, deadline=deadline, cancelled=cancelled)
            else:
                data = self.executor.call(name, args.model_dump())
            validate_tool_result(name, data)
            if name in {"get_neighbors", "find_paths"}:
                data = self.graph_evidence(name, args, data)
            evidence_ids = collect_evidence_ids(data)
            if name == "read_evidence":
                evidence_ids.append(args.evidence_id)
            for eid in evidence_ids:
                validate_evidence(self.executor.store, self.executor.report, eid)
            # Whole results are persisted by the runtime before prompt compaction.
            encoded = json.dumps(data, ensure_ascii=False).encode()
            result = ToolResult(
                call_id=call_id,
                tool=name,
                status="ok",
                data=data,
                evidence_ids=sorted(set(evidence_ids)),
                truncated=bool(isinstance(data, dict) and data.get("truncated")),
                seconds=time.monotonic() - started,
            )
            if len(encoded) > self.max_result_bytes:
                result.truncated = True
                result.payload_offloaded = True
                result.artifact_id = digest(data)
            if deadline is not None and time.monotonic() > deadline:
                result.status, result.error_code, result.retryable = "error", "tool_timeout", False
            return result
        except (RepoScopeError, ValidationError) as exc:
            code = exc.code if isinstance(exc, RepoScopeError) else "invalid_tool_arguments"
            recoverable = code in {"invalid_tool_arguments", "not_found", "invalid_symbol", "model_unavailable"}
            return ToolResult(
                call_id=call_id,
                tool=name,
                status="error",
                error_code=code,
                data=self.symbol_recovery(name, args)
                if code == "invalid_symbol" and name in {"get_neighbors", "find_paths"}
                else None,
                retryable=name != "run_tests" and recoverable,
                seconds=time.monotonic() - started,
            )

    def symbol_recovery(self, name, args):
        """Explain an invalid binding using only this report's snapshots; never retarget."""
        fields = ("symbol_id",) if name == "get_neighbors" else ("source_id", "target_id")
        bindings = []
        for field in fields:
            symbol_id = getattr(args, field)
            for snapshot_id in sorted(self.executor.allowed):
                snapshot = self.executor.store.snapshot(snapshot_id)
                symbol = next((s for s in snapshot.symbols if s.symbol_id == symbol_id), None)
                if symbol is not None:
                    bindings.append(
                        {
                            "field": field,
                            "symbol_id": symbol_id,
                            "snapshot_id": snapshot_id,
                            "path": symbol.path,
                            "qualname": symbol.qualname,
                            "lookup": {
                                "tool": "find_symbol",
                                "arguments": {"snapshot_id": args.snapshot_id, "query": symbol.qualname or symbol.path},
                            },
                        }
                    )
        return {
            "snapshot_id": args.snapshot_id,
            "symbol_bindings": bindings,
            "meaning": "Query rejected. Use each symbol's own snapshot; find_symbol can locate candidates in the requested version. No counterpart is assumed, including for deleted symbols.",
        }

    def graph_evidence(self, name, args, data):
        snapshot = self.executor.store.snapshot(args.snapshot_id)
        symbols = {symbol.symbol_id: symbol for symbol in snapshot.symbols}
        edges = data["relations"] if name == "get_neighbors" else [edge for path in data["paths"] for edge in path]
        known = {digest(edge.model_dump()) for edge in snapshot.relations}
        if any(digest(edge) not in known for edge in edges):
            raise RepoScopeError("invalid_tool_result", "Graph tool returned an edge outside its snapshot")
        if name == "get_neighbors":
            data = {
                **data,
                "neighbor_query": {
                    "snapshot_id": args.snapshot_id,
                    "symbol_id": args.symbol_id,
                    "direction": args.direction,
                    "label": symbols[args.symbol_id].path + ":" + (symbols[args.symbol_id].qualname or "<module>"),
                    "sides": [
                        side
                        for side in ("base", "head")
                        if args.snapshot_id == self.executor.report[side]["snapshot_id"]
                    ],
                },
                "relationship_summary": neighbor_summary(
                    edges, args.direction, scope="returned_static_edges", edges_omitted=data.get("truncated", False)
                ),
            }
        ids = {args.symbol_id} if name == "get_neighbors" else {args.source_id, args.target_id}
        ids.update(edge["source_id"] for edge in edges)
        ids.update(edge["target_id"] for edge in edges)
        selected = [symbols[sid] for sid in sorted(ids)[:30]]
        source_refs = [
            {
                "symbol_id": symbol.symbol_id,
                "snapshot_id": snapshot.snapshot_id,
                "path": symbol.path,
                "qualname": symbol.qualname,
                "evidence_id": self.executor.store.evidence(snapshot, symbol),
            }
            for symbol in selected
        ]
        if name == "get_neighbors":
            data["call_neighbors"] = call_neighbors(edges, data["neighbor_query"], source_refs)
        unknowns = [
            row
            for row in snapshot.unresolved
            if any(
                row.get("path") == symbol.path and symbol.start <= row.get("line", 0) <= symbol.end
                for symbol in selected
            )
        ]
        return {
            **data,
            "source_evidence": source_refs,
            "evidence_ids": [row["evidence_id"] for row in source_refs],
            "evidence_ids_total": len(ids),
            "evidence_ids_truncated": len(ids) > len(selected),
            "unresolved": [unresolved_source(self.executor.store, snapshot, row) for row in unknowns[:20]],
            "unresolved_scope": UNRESOLVED_SCOPE,
            "unresolved_source_scope": "One complete source line per excerpt; statement and surrounding body may be omitted.",
            "unresolved_total": len(unknowns),
            "unresolved_truncated": len(unknowns) > 20,
            "snapshot_unresolved_count": len(snapshot.unresolved),
            "limitation": "Static relationships only; empty paths do not establish dynamic unreachability",
        }


def collect_evidence_ids(value):
    ids = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "evidence_id" and isinstance(item, str):
                ids.append(item)
            elif key in {"evidence_ids", "counterevidence_ids"} and isinstance(item, list):
                ids.extend(eid for eid in item if isinstance(eid, str))
            else:
                ids.extend(collect_evidence_ids(item))
    elif isinstance(value, list):
        for item in value:
            ids.extend(collect_evidence_ids(item))
    return ids
