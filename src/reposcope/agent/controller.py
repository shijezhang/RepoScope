"""Frozen bounded controller retained as the legacy experiment arm."""

import json
import time

from reposcope.agent.context import pack_context
from reposcope.agent.tools import TOOLS, ToolExecutor
from reposcope.config import RepoScopeError
from reposcope.models import digest


class Controller(ToolExecutor):
    def run(self, cancelled=lambda: False):
        started, results = time.monotonic(), []
        context_packing = []
        completion_reason = "decision_limit"
        decision_after_test_feedback = False
        schemas = {
            name: cls.model_json_schema()
            for name, cls in TOOLS.items()
            if name != "run_tests" or self.test_executor is not None
        }
        schemas["finish"] = {}
        run_id = self.report["run_id"]
        with self.store.connect() as db:
            prior = [
                json.loads(row[0])
                for row in db.execute("SELECT data FROM tool_calls WHERE run_id=? ORDER BY rowid", (run_id,))
            ]
        seen = {row["id"] for row in prior}
        results.extend(prior)
        try:
            for _ in range(max(0, 6 - len(prior))):
                if cancelled():
                    raise RepoScopeError("cancelled", "Agent cancelled")
                if (
                    time.monotonic() - started > 60
                    or len(results) >= 12
                    or sum(self.provider.usage[k] for k in ("input_tokens", "output_tokens")) >= 12000
                ):
                    raise RepoScopeError("budget_exceeded", "Agent lookup budget exhausted")
                remaining = 12000 - sum(self.provider.usage[k] for k in ("input_tokens", "output_tokens"))
                available_schemas = {
                    name: schema for name, schema in schemas.items() if name != "run_tests" or not self.test_submitted
                }
                context, packing = pack_context(
                    self.report,
                    results,
                    available_schemas,
                    remaining,
                    self.test_executor is not None and not self.test_submitted,
                )
                packing["available_tools"] = sorted(available_schemas)
                packing["included_result_tools"] = [row["tool"] for row in context["prior_results"]]
                context_packing.append(packing)
                decision = self.provider.decide(context, available_schemas)
                decision_after_test_feedback |= any(
                    row["tool"] in {"run_tests", "get_test_result"} and row["result"].get("total_test_results", 0) > 0
                    for row in context["prior_results"]
                )
                if decision.tool == "finish":
                    completion_reason = "model_finished"
                    break
                key = digest([run_id, decision.tool, decision.arguments])
                if key in seen:
                    raise RepoScopeError("no_new_evidence", "Repeated lookup stopped")
                seen.add(key)
                result = self.call(decision.tool, decision.arguments)
                row = {
                    "id": key,
                    "tool": decision.tool,
                    "arguments": decision.arguments,
                    "summary": decision.summary,
                    "result": result,
                }
                with self.store.connect() as db:
                    db.execute("INSERT OR IGNORE INTO tool_calls VALUES(?,?,?)", (key, run_id, json.dumps(row)))
                results.append(row)
            else:
                self.report["limitations"].append("Agent decision rounds exhausted")
        except (RepoScopeError, ValueError) as exc:
            completion_reason = exc.code if isinstance(exc, RepoScopeError) else "invalid_tool_arguments"
            self.report["limitations"].append(str(exc))
        self.report["tool_calls"] = results
        self.report["metadata"]["agent"] = {
            "model": self.provider.model,
            "usage": self.provider.usage,
            "provider_diagnostics": getattr(self.provider, "diagnostics", []),
            "seconds": time.monotonic() - started,
            "prompt_version": "lookup-v4-explicit-contracts",
            "completion_reason": completion_reason,
            "decision_after_test_feedback": decision_after_test_feedback,
            "request_options": getattr(self.provider, "request_options", {}),
            "context_packing": context_packing,
            "mode": "bounded investigation and validation"
            if self.test_executor is not None
            else "read-only gap investigation",
            "test_validation_submitted": self.test_submitted,
        }
        return self.report
