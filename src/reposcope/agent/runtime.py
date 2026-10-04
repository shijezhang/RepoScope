"""Durable evidence investigation with an explicit or LangGraph control backend."""

import hashlib
import json
import time
from copy import deepcopy
from pathlib import Path
from typing import TypedDict

from pydantic import Field, ValidationError

from reposcope.agent.contracts import (
    PROMPT_VERSION,
    SCHEMA_VERSION,
    AgentAnswer,
    AgentBudget,
    AgentFeatures,
    InvestigationPlan,
    StrictModel,
    ToolResult,
)
from reposcope.agent.planner import assess_observation, initial_plan
from reposcope.agent.references import ReferenceCodec, ReferenceProviderView
from reposcope.agent.repo_map import repo_map
from reposcope.agent.retrieval import FrozenRetrieval, freeze_retrieval
from reposcope.agent.semantic_review import review_answer
from reposcope.agent.state import AgentJournal
from reposcope.agent.tools import ToolExecutor, ToolRegistry
from reposcope.agent.verifier import counterexample_checks, validate_answer, validate_plan
from reposcope.agent.working_context import prepare_context
from reposcope.config import RepoScopeError
from reposcope.llm.investigation import InvestigationProvider
from reposcope.models import digest

STOPPED = {"done", "await_input", "needs_attention", "cancelled", "interrupted"}


class ReadResult(StrictModel):
    artifact_id: str = Field(min_length=64, max_length=64)


class ControlPointer(TypedDict):
    run_id: str
    phase: str
    version: int


def implementation_hash():
    root = Path(__file__).resolve().parents[1]
    return digest(
        {
            str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob("*.py"))
        }
    )


def validation_scope(store, report, budget):
    repo = store.get("repositories", report["repo_id"])
    profile_id = repo.get("profile_id")
    profile = None
    if profile_id:
        # The executor performs its own profile validation before execution too.
        from pathlib import Path

        if Path(profile_id).name != profile_id:
            raise RepoScopeError("invalid_profile", "Invalid execution profile")
        path = store.settings.home / "profiles" / (profile_id + ".json")
        if path.exists():
            profile = json.loads(path.read_text())
    binding = {
        "run_id": report["run_id"],
        "repo_id": report["repo_id"],
        "base": report["base"],
        "head": report["head"],
        "plan_id": report["test_plan"]["plan_id"],
        "profile_id": profile_id,
        "profile_hash": digest(profile),
        "budget": budget,
        "test_seconds": store.settings.test_seconds,
        "attempt": 1,
        "test_assets": "Frozen base/head repository trees; runner records collection and selected asset hashes",
    }
    return {**binding, "scope_hash": digest(binding)}


class AgentRuntime:
    def __init__(
        self,
        store,
        report,
        provider=None,
        test_executor=None,
        *,
        allow_tests=False,
        backend="durable",
        cancelled=lambda: False,
        stop_reason=None,
        fault=None,
    ):
        self._segment_started = time.monotonic()
        self._measured_action_seconds = 0.0
        self.store, self.report = store, deepcopy(report)
        self.run_id = report["run_id"]
        self.journal = AgentJournal(store)
        self.provider = provider or InvestigationProvider()
        self.test_executor = test_executor
        self.validation_deadline = None
        self.current_validation_scope = None
        self.cancelled, self.fault = cancelled, fault or (lambda point: None)
        self.external_stop_reason = stop_reason
        state = self.journal.load(self.run_id)
        if state is None:
            try:
                budget = AgentBudget.model_validate(getattr(store.settings, "agent_budget", {})).model_dump()
                features = AgentFeatures.model_validate(store.settings.agent_features).model_dump()
            except ValidationError as exc:
                raise RepoScopeError(
                    "agent_configuration_error", "Agent budget or feature configuration failed validation"
                ) from exc
            retrieval = freeze_retrieval(store, report, getattr(store.settings, "agent_retrieval_profile", "basic"))
            scope = validation_scope(store, report, budget)
            parent_id = store.job(self.run_id)["payload"].get("parent_run_id")
            prior_question, inherited_evidence = None, []
            if parent_id:
                parent = store.job(parent_id)["report"]
                if not parent or parent["repo_id"] != report["repo_id"]:
                    raise RepoScopeError("invalid_parent", "Follow-up parent must belong to the same repository")
                prior_question = parent.get("question") if parent else None
                if parent and parent["base"] == report["base"] and parent["head"] == report["head"]:
                    parent_state = self.journal.load(parent_id)
                    inherited_evidence = parent_state.get("evidence_seen", []) if parent_state else []
            state = self.journal.create(
                self.run_id,
                {
                    "phase": "plan",
                    "backend": backend,
                    "schema_version": SCHEMA_VERSION,
                    "prompt_version": PROMPT_VERSION,
                    "budget": budget,
                    "features": features,
                    "finish_only": features["single_shot"],
                    "retrieval": retrieval,
                    "manifest": {
                        "base": report["base"],
                        "head": report["head"],
                        "parser": report["metadata"].get("parser"),
                        "retrieval": retrieval,
                        "model": self.provider.model,
                        "destination": getattr(self.provider, "base_url", "test"),
                        "tool_mode": getattr(self.provider, "mode", "json"),
                        "request_options": getattr(self.provider, "request_options", {}),
                        "tokenizer": getattr(getattr(self.provider, "token_budget", None), "binding", {}),
                        "implementation_hash": implementation_hash(),
                        "schema_version": SCHEMA_VERSION,
                        "prompt_version": PROMPT_VERSION,
                        "budget": budget,
                        "features": features,
                        "validation_scope": scope,
                    },
                    "phase_started_at": time.time(),
                    "created_at": time.time(),
                    "model_index": 0,
                    "plan": initial_plan(report),
                    "history": [],
                    "evidence_seen": [],
                    "graph_facts_seen": [],
                    "source_content_seen": [],
                    "artifact_content_seen": [],
                    "references": {},
                    "initial_plan_pending": features["planning"] and not features["single_shot"],
                    "replan_pending": False,
                    "plan_revision_count": 0,
                    "observations_since_plan": 0,
                    "plan_origin": "deterministic_seed",
                    "execution_policy": "read_only"
                    if test_executor is None
                    else "authorized"
                    if allow_tests
                    else "approval_required",
                    "known_symbols": {},
                    "no_progress": 0,
                    "repairs": 0,
                    "packing": [],
                    "approval": None,
                    "pending": None,
                    "authorization": {
                        "status": "approved" if allow_tests else "not_granted",
                        "scope_hash": scope["scope_hash"],
                        "expires_at": time.time() + 86400,
                    },
                    "reason": None,
                    "answer": None,
                    "repo_map": [],
                    "parent_run_id": parent_id,
                    "prior_question": prior_question,
                    "inherited_evidence": inherited_evidence,
                },
            )
            self.journal.event(self.run_id, "plan", "run_created", manifest_hash=digest(state["manifest"]))
        if state["schema_version"] != SCHEMA_VERSION:
            raise RepoScopeError("agent_version_mismatch", "Checkpoint schema requires explicit migration")
        if state["manifest"].get("implementation_hash") != implementation_hash():
            raise RepoScopeError(
                "agent_version_mismatch", "Implementation changed; use a new run or explicit checkpoint migration"
            )
        if state["manifest"]["base"] != report["base"] or state["manifest"]["head"] != report["head"]:
            raise RepoScopeError("invalid_snapshot", "Checkpoint is bound to different snapshots")
        if (
            state["manifest"]["model"] != self.provider.model
            or state["manifest"]["destination"] != getattr(self.provider, "base_url", "test")
            or state["manifest"]["tool_mode"] != getattr(self.provider, "mode", "json")
            or state["manifest"].get("request_options", {}) != getattr(self.provider, "request_options", {})
            or state["manifest"].get("tokenizer", {})
            != getattr(getattr(self.provider, "token_budget", None), "binding", {})
        ):
            raise RepoScopeError("model_scope_changed", "Provider identity changed since this investigation started")
        self.state = state
        self._prior_overhead = state.get("overhead_seconds", 0.0)
        self.reference_codec = ReferenceCodec(state.get("references", {}))
        self.context_provider = (
            ReferenceProviderView(self.provider, self.reference_codec)
            if state["features"]["compact_references"]
            else self.provider
        )
        self.executor = ToolExecutor(store, self.report, provider=self.provider, test_executor=test_executor)
        self.registry = ToolRegistry(self.executor, FrozenRetrieval(store, report, state["retrieval"]))

    def save(self, **updates):
        self.state.update(updates)
        self.state["overhead_seconds"] = self.overhead_seconds()
        self.state = self.journal.save(self.run_id, self.state, self.state["version"])

    def overhead_seconds(self):
        return self._prior_overhead + max(0.0, time.monotonic() - self._segment_started - self._measured_action_seconds)

    def refresh_report(self):
        persisted = self.store.job(self.run_id)["report"]
        if persisted and persisted["revision"] >= self.report["revision"]:
            self.report = deepcopy(persisted)
        self.executor.report = self.report

    def usage(self):
        usage = self.journal.usage(self.run_id)
        usage["overhead_seconds"] = self.overhead_seconds()
        usage["active_seconds"] = usage["action_seconds"] + usage["overhead_seconds"]
        return usage

    def schemas(self):
        if self.state.get("initial_plan_pending"):
            return {"update_plan": InvestigationPlan.model_json_schema()}
        if self.state.get("finish_only"):
            return {"finish": AgentAnswer.model_json_schema()}
        if self.state.get("replan_pending"):
            return {"update_plan": InvestigationPlan.model_json_schema()}
        validation_used = any(action["kind"] == "validation" for action in self.journal.actions(self.run_id))
        schemas = self.registry.schemas(allow_validation=not validation_used and self.test_executor is not None)
        history = self.state.get("history", [])
        if history and self.state["features"]["planning"]:
            schemas["update_plan"] = {
                **InvestigationPlan.model_json_schema(),
                "description": "Revise hypotheses after evidence changes the plan. Never invent evidence.",
            }
        if not any(row["tool"] == "get_neighbors" for row in history):
            schemas.pop("find_paths", None)
        if not self.state["features"]["graph_expansion"]:
            for name in ("get_neighbors", "find_paths"):
                schemas.pop(name, None)
        if not self.state["features"]["adaptive_queries"]:
            for name in ("find_symbol", "search_code"):
                schemas.pop(name, None)
        if not self.report.get("executions"):
            schemas.pop("get_test_result", None)
        if any(
            row["tool"] in {"run_tests", "get_test_result"}
            and isinstance(row["result"].get("data"), dict)
            and row["result"]["data"].get("total_test_results")
            for row in history
        ):
            schemas.pop("get_test_result", None)
        schemas["finish"] = {
            **AgentAnswer.model_json_schema(),
            "description": "Return the final evidence-bound answer and unresolved questions.",
        }
        if self.report.get("changes") or any(row["result"].get("artifact_id") for row in history):
            schemas["read_result"] = {
                **ReadResult.model_json_schema(),
                "description": "Read a stored result or a paired change window from change_catalog by artifact ID.",
            }
        return schemas

    def step(self):
        self.state = self.journal.load(self.run_id)
        phase = self.state["phase"]
        if phase in STOPPED:
            return
        if self.cancelled():
            reason = self.external_stop_reason() if self.external_stop_reason else "cancelled"
            reason = reason or "cancelled"
            self.save(
                phase="interrupted"
                if reason == "interrupted"
                else "cancelled"
                if reason == "cancelled"
                else "synthesize",
                reason=reason,
                resume_phase=phase,
            )
            if self.state["phase"] == "synthesize":
                self._synthesize()
            return
        self.refresh_report()
        self.journal.event(self.run_id, phase, "step_started", version=self.state["version"])
        try:
            getattr(self, "_" + phase)()
        except (RepoScopeError, ValidationError) as exc:
            code = exc.code if isinstance(exc, RepoScopeError) else "invalid_model_arguments"
            self.journal.event(self.run_id, phase, "step_failed", error_code=code)
            self.save(phase="synthesize", reason=code, feedback={"error_code": code})
        self.fault("after_step")

    def _plan(self):
        mapping = repo_map(self.store, self.report)
        for row in mapping:
            self.state["known_symbols"][row["symbol_id"]] = {
                key: row[key] for key in ("symbol_id", "snapshot_id", "path", "qualname", "evidence_id")
            }
        if not self.state["features"]["planning"]:
            self.state["plan"] = {
                "goal": self.report.get("question", ""),
                "hypotheses": [],
                "next_action": "Answer through the offered tools",
                "stop_condition": "Finish or retain unknowns",
            }
            self.state["plan_origin"] = "disabled"
        self.save(repo_map=mapping, phase="investigate")

    def _investigate(self):
        index = self.state["model_index"]
        action_id = digest([self.run_id, "model", index, PROMPT_VERSION])
        action = self.journal.action(action_id)
        if action and action["status"] == "reserved":
            self.save(phase="needs_attention", reason="model_response_unknown")
            return
        if action:
            receipt = action["result"]
        else:
            usage = self.usage()
            remaining = self.state["budget"]["tokens"] - usage["charged_tokens"]
            finalizing = (
                self.state.get("finish_only")
                or (usage["decisions"] > 0 and remaining < 9000)
                or usage["decisions"] >= self.state["budget"]["decisions"] - 1
            )
            answer_reserve = None
            next_charge_estimate = None
            if usage["decisions"] and not finalizing:
                try:
                    _, answer_packing = prepare_context(
                        self.report,
                        self.state,
                        self.context_provider,
                        {"finish": AgentAnswer.model_json_schema()},
                        remaining,
                        self.journal,
                    )
                    answer_reserve = answer_packing["request_upper_bound"]
                    next_charge_estimate = max(
                        self.state["budget"]["output_tokens"],
                        (usage["charged_tokens"] + usage["decisions"] - 1) // usage["decisions"],
                    )
                    finalizing = remaining < answer_reserve + next_charge_estimate
                except RepoScopeError as exc:
                    if exc.code != "budget_exceeded":
                        raise
                    # Fail under the existing budget guard rather than spending
                    # the remaining tokens on a plan with no room for an answer.
                    finalizing = True
            schemas = {"finish": AgentAnswer.model_json_schema()} if finalizing else self.schemas()
            omitted_tools = []
            removable = [
                "update_plan",
                "get_test_candidates",
                "find_paths",
                "get_neighbors",
                "find_symbol",
                "search_code",
                "read_result",
                "read_evidence",
                "get_test_result",
                "run_tests",
            ]
            while True:
                try:
                    wire, packing = prepare_context(
                        self.report, self.state, self.context_provider, schemas, remaining, self.journal
                    )
                    break
                except RepoScopeError as exc:
                    if exc.code != "budget_exceeded" or not removable:
                        raise
                    name = removable.pop(0)
                    if name in schemas:
                        schemas.pop(name)
                        omitted_tools.append(name)
            packing.update(available_tools=sorted(schemas), budget_omitted_tools=omitted_tools)
            packing.update(
                answer_reserve_bound=answer_reserve,
                next_model_charge_estimate=next_charge_estimate,
                headroom_finalization=bool(finalizing and answer_reserve is not None),
            )
            self.save(references=dict(self.reference_codec.references))
            timeout = min(25, self.state["budget"]["active_seconds"] - self.usage()["active_seconds"])
            if timeout <= 0:
                raise RepoScopeError("budget_exceeded", "Active-time budget exhausted")
            acquired = self.journal.reserve(
                self.run_id,
                action_id,
                "model",
                {
                    "wire_hash": digest(wire),
                    "wire_artifact_id": digest(wire),
                    "model": self.provider.model,
                    "packing": packing,
                },
                self.state["budget"],
                packing["request_upper_bound"],
                timeout,
            )
            if not acquired:
                self.save(phase="needs_attention", reason="model_response_unknown")
                return
            self.journal.artifact(self.run_id, wire)
            self.fault("before_model")
            started = time.monotonic()
            wire_decision = None
            try:
                decision = self.provider.decide_wire(wire, timeout)
                wire_decision = decision.model_dump()
                if self.state["features"]["compact_references"]:
                    decision.arguments = self.reference_codec.transform(decision.arguments, decode=True)
                if packing.get("reference_migration"):
                    from reposcope.agent.reference_migration import apply_migration

                    if decision.tool != "finish":
                        raise RepoScopeError("invalid_reference_migration", "Migration only permits finish")
                    try:
                        decision.arguments = apply_migration(
                            self.store,
                            self.report,
                            self.reference_codec.references,
                            json.loads(self.state["feedback"]["reference_repair_draft_json"]),
                            decision.arguments,
                        )
                    except ValidationError as exc:
                        raise RepoScopeError(
                            "invalid_reference_migration", "Patch does not match migration schema"
                        ) from exc
                receipt = {
                    **(self.provider.last_receipt or {}),
                    "wire_decision": wire_decision,
                    "decision": decision.model_dump(),
                }
            except RepoScopeError as exc:
                receipt = {
                    **(self.provider.last_receipt or {}),
                    "error_code": exc.code,
                    "error_message": str(exc)[:500],
                    "retryable": exc.retryable,
                }
                if wire_decision is not None and (
                    packing.get("reference_migration") or exc.code in {"invalid_reference_type", "unknown_reference"}
                ):
                    receipt["wire_decision"] = wire_decision
                    receipt["reference_repair_hints"] = self.reference_codec.repair_hints(wire_decision["arguments"])
            elapsed = time.monotonic() - started
            self._measured_action_seconds += elapsed
            self.fault("after_model_before_receipt")
            self.journal.settle(action_id, receipt, elapsed, "failed" if receipt.get("error_code") else "completed")
            self.journal.event(
                self.run_id,
                "investigate",
                "model_result",
                action_id=action_id,
                usage=receipt.get("usage"),
                diagnostic=receipt.get("diagnostic"),
                decision=receipt.get("decision"),
                error_code=receipt.get("error_code"),
                packing=packing,
            )
            self.state["packing"].append(packing)
        self.state["model_index"] = index + 1
        if receipt.get("error_code"):
            if receipt.get("retryable") and self.state["repairs"] < 1 and not self.state["features"]["single_shot"]:
                feedback = {
                    "error_code": receipt["error_code"],
                    "error_message": receipt.get("error_message"),
                    "instruction": "Correct the decision once within the remaining budget",
                }
                draft = receipt.get("wire_decision")
                repair_answer = bool(draft and draft["tool"] == "finish")
                if repair_answer:
                    # A string preserves the original wire handles: encoding an
                    # unvalidated nested draft would create aliases for aliases.
                    feedback["reference_repair_draft_json"] = json.dumps(draft["arguments"], ensure_ascii=False)
                    feedback["reference_repair_hints"] = receipt.get("reference_repair_hints", [])
                self.save(
                    repairs=self.state["repairs"] + 1,
                    feedback=feedback,
                    finish_only=self.state.get("finish_only", False) or repair_answer,
                )
            else:
                self.save(phase="synthesize", reason=receipt["error_code"])
            return
        self.save(pending=receipt["decision"], pending_provider_call_id=receipt.get("provider_call_id"), phase="act")

    def _act(self):
        decision = self.state["pending"]
        name, arguments = decision["tool"], decision.get("arguments", {})
        model_action = self.journal.action(
            digest([self.run_id, "model", self.state["model_index"] - 1, PROMPT_VERSION])
        )
        offered = (model_action or {}).get("request", {}).get("packing", {}).get("available_tools", [])
        if name not in offered:
            self.journal.event(
                self.run_id,
                "act",
                "tool_rejected",
                tool=name,
                error_code="invalid_tool",
                policy=self.state.get("execution_policy"),
                executed=False,
            )
            if self.state["repairs"] < 1:
                self.save(
                    phase="investigate",
                    pending=None,
                    repairs=self.state["repairs"] + 1,
                    feedback={
                        "error_code": "invalid_tool",
                        "error_message": "This action is unavailable. Choose only an offered tool; read_only forbids test requests.",
                        "offered_tools": offered,
                    },
                )
                return
            raise RepoScopeError("invalid_tool", "Model selected an action that was not offered in this step")
        call_id = digest([self.run_id, "tool", self.state["model_index"], name, arguments])
        action = self.journal.action(call_id)
        # Existing intents/results are reconciled read-only, even if their old authorization expired.
        if name == "run_tests" and action is None:
            args = self.registry.validate(name, arguments)
            if args.run_id != self.run_id or args.plan_id != self.report["test_plan"]["plan_id"]:
                raise RepoScopeError("invalid_plan", "Validation does not match this investigation")
            scope = validation_scope(self.store, self.report, self.state["budget"])
            auth = self.state.get("approval") or self.state["authorization"]
            if (
                auth.get("status") != "approved"
                or auth.get("scope_hash") != scope["scope_hash"]
                or auth.get("expires_at", 0) <= time.time()
            ):
                if auth.get("status") == "denied":
                    self.save(phase="synthesize", reason="validation_denied")
                    return
                self.save(
                    phase="await_input",
                    approval={"status": "pending", **scope, "expires_at": time.time() + 86400},
                    wait_started_at=time.time(),
                )
                self.journal.event(self.run_id, "await_input", "approval_requested", scope=scope)
                return
            if self.test_executor is None:
                raise RepoScopeError("test_environment_unavailable", "No registered validation executor")
            self.current_validation_scope = scope
        if action and action["status"] == "reserved" and action["kind"] == "validation":
            # A completed worker comparison can safely reconcile an intent whose receipt was lost.
            comparisons = [
                row
                for row in self.report["executions"]
                if row.get("kind") == "comparison" and row.get("execution_id") == self.run_id
            ]
            if comparisons:
                result = self.registry.invoke("get_test_result", {"run_id": self.run_id}, call_id)
                result.tool = "run_tests"
                timings = []
                for row in self.report["executions"]:
                    values = [row] if row.get("kind") == "collection" else [row.get("base", {}), row.get("head", {})]
                    for value in values:
                        if (
                            value.get("execution_id", "").startswith(self.run_id + "-")
                            and value.get("wall_seconds") is not None
                        ):
                            timings.append(value)
                if timings:
                    elapsed = max(
                        sum(row["wall_seconds"] for row in timings),
                        max(row["started_at"] + row["wall_seconds"] for row in timings) - action["created"],
                    )
                else:
                    elapsed = min(self.state["budget"]["active_seconds"], max(0, time.time() - action["created"]))
                self.journal.settle(call_id, result.model_dump(), elapsed)
                action = self.journal.action(call_id)
                self.journal.event(self.run_id, "act", "execution_reconciled", action_id=call_id)
            else:
                self.save(phase="needs_attention", reason="execution_result_unknown")
                return
        if action and action["status"] != "reserved":
            result = ToolResult.model_validate(action["result"])
            if result.status == "ok" and name == "update_plan":
                self.apply_plan(result.data["plan"])
            elif result.status == "ok" and name == "finish":
                self.state["answer"], self.state["reason"] = result.data, "model_finished"
        else:
            cached = next(
                (
                    row
                    for row in self.state["history"]
                    if row["tool"] == name
                    and row["arguments"] == arguments
                    and name not in {"update_plan", "finish"}
                    and row["result"]["status"] in {"ok", "cached"}
                    and not row["result"].get("error_code")
                    and (
                        name not in {"get_test_candidates", "get_test_result"}
                        or row.get("report_revision") == self.report["revision"]
                    )
                ),
                None,
            )
            if cached:
                result = ToolResult.model_validate(cached["result"])
                result = result.model_copy(
                    update={"status": "cached", "call_id": call_id, "seconds": 0, "replayed_unknown_attempts": 0}
                )
                acquired = self.journal.reserve(
                    self.run_id, call_id, "tool", {"cached_from": cached["call_id"]}, self.state["budget"]
                )
                if not acquired:
                    self.save(phase="needs_attention", reason="read_action_in_flight")
                    return
                self.journal.settle(call_id, result.model_dump(), 0)
            else:
                kind = "validation" if name == "run_tests" else "tool"
                remaining = self.state["budget"]["active_seconds"] - self.usage()["active_seconds"]
                timeout = min(remaining, self.state["budget"]["tool_seconds"]) if kind == "tool" else remaining
                if timeout <= 0:
                    raise RepoScopeError("budget_exceeded", "Active-time budget exhausted before tool execution")
                prior_unknown_seconds = 0
                if action is None:
                    acquired = self.journal.reserve(
                        self.run_id,
                        call_id,
                        kind,
                        {
                            "tool": name,
                            "arguments": arguments,
                            "scope": validation_scope(self.store, self.report, self.state["budget"])
                            if kind == "validation"
                            else None,
                        },
                        self.state["budget"],
                        seconds=timeout,
                    )
                    if not acquired:
                        self.save(
                            phase="needs_attention",
                            reason="execution_result_unknown" if kind == "validation" else "read_action_in_flight",
                        )
                        return
                else:
                    prior_unknown_seconds = self.journal.reserve_read_replay(call_id, self.state["budget"], timeout)
                self.fault("before_tool")
                started = time.monotonic()
                result = self._invoke(name, arguments, call_id, timeout)
                elapsed = time.monotonic() - started
                self._measured_action_seconds += elapsed
                if action is not None:
                    result.replayed_unknown_attempts = 1
                self.fault("after_tool_before_receipt")
                self.journal.settle(
                    call_id,
                    result.model_dump(),
                    prior_unknown_seconds + elapsed,
                    "failed" if result.status == "error" else "completed",
                )
        self.fault("after_tool_receipt")
        artifact_id = self.journal.artifact(self.run_id, result.data)
        full_result = result.model_dump()
        full_result["artifact_id"] = artifact_id
        history = self.state["history"] + [
            {
                "call_id": call_id,
                "provider_call_id": self.state.get("pending_provider_call_id"),
                "report_revision": self.report["revision"],
                "tool": name,
                "arguments": arguments,
                "summary": decision.get("summary", ""),
                "result": full_result,
            }
        ]
        self.journal.event(
            self.run_id,
            "act",
            "tool_result",
            call_id=call_id,
            tool=name,
            status=result.status,
            evidence_ids=result.evidence_ids,
            error_code=result.error_code,
            seconds=result.seconds,
            artifact_id=artifact_id,
        )
        self.save(
            history=history,
            latest=full_result,
            pending=None,
            phase=("review" if self.state["features"].get("semantic_review") else "done")
            if name == "finish" and result.status == "ok"
            else "assess",
        )

    def _review(self):
        review_answer(self)

    def _invoke(self, name, arguments, call_id, timeout):
        started = time.monotonic()
        try:
            if name == "update_plan":
                plan = validate_plan(self.store, self.report, arguments).model_dump()
                self.apply_plan(plan)
                data = {"plan": plan}
            elif name == "finish":
                data = validate_answer(self.store, self.report, arguments)
                self.state["answer"] = data
                self.state["reason"] = "model_finished"
            elif name == "read_result":
                args = ReadResult.model_validate(arguments)
                data = self.journal.read_artifact(self.run_id, args.artifact_id)
            else:
                if name == "run_tests":
                    self.validation_deadline = started + timeout
                result = self.registry.invoke(
                    name, arguments, call_id, deadline=started + timeout, cancelled=self.cancelled
                )
                self.refresh_report()
                return result
            return ToolResult(call_id=call_id, tool=name, status="ok", data=data, seconds=time.monotonic() - started)
        except (RepoScopeError, ValidationError) as exc:
            code = exc.code if isinstance(exc, RepoScopeError) else "invalid_tool_arguments"
            return ToolResult(
                call_id=call_id,
                tool=name,
                status="error",
                error_code=code,
                error_message=str(exc)[:500]
                if isinstance(exc, RepoScopeError)
                else "Arguments do not match the provided schema",
                retryable=code in {"invalid_tool_arguments", "invalid_answer", "invalid_plan", "not_found"},
                seconds=time.monotonic() - started,
            )

    def apply_plan(self, plan):
        revisions = sum(
            row["tool"] == "update_plan" and row["result"]["status"] == "ok" for row in self.state["history"]
        )
        self.state.update(
            plan=plan,
            initial_plan_pending=False,
            replan_pending=False,
            plan_origin="model",
            observations_since_plan=0,
            plan_revision_count=revisions,
        )
        closed = all(
            h["status"] in {"supported", "contradicted"} and all(g["resolved"] for g in h["gaps"])
            for h in plan["hypotheses"]
        )
        if revisions and (plan.get("ready_to_answer") or closed):
            self.state["finish_only"] = True

    def validation_cancelled(self):
        return self.cancelled() or (
            self.validation_deadline is not None and time.monotonic() >= self.validation_deadline
        )

    def _assess(self):
        result = self.state["latest"]
        if result["status"] == "ok" and isinstance(result.get("data"), dict):
            data = result["data"]
            for hit in data.get("hits", []):
                symbol = hit["symbol"]
                self.state["known_symbols"][symbol["symbol_id"]] = {
                    **{key: symbol[key] for key in ("symbol_id", "snapshot_id", "path", "qualname")},
                    "evidence_id": hit["evidence_id"],
                }
            for reference in data.get("source_evidence", []):
                self.state["known_symbols"][reference["symbol_id"]] = dict(reference)
        seen = set(self.state["evidence_seen"])
        evidence = set(result.get("evidence_ids", []))
        progress = bool(evidence - seen)
        content_seen = set(self.state.get("source_content_seen", []))
        artifact_seen = set(self.state.get("artifact_content_seen", []))
        if result["tool"] == "read_evidence" and result["status"] == "ok":
            progress |= bool(evidence - content_seen)
            content_seen.update(evidence)
        if result["tool"] == "read_result" and result["status"] == "ok":
            artifact_id = self.state["history"][-1]["arguments"]["artifact_id"]
            progress |= artifact_id not in artifact_seen
            artifact_seen.add(artifact_id)
        facts_seen = set(self.state.get("graph_facts_seen", []))
        facts = set()
        if result["tool"] in {"get_neighbors", "find_paths"} and isinstance(result.get("data"), dict):
            data = result["data"]
            facts.update(digest(["edge", edge]) for edge in data.get("relations", []))
            facts.update(digest(["path", path]) for path in data.get("paths", []))
            facts.update(digest(["unresolved", row]) for row in data.get("unresolved", []))
            progress |= bool(facts - facts_seen)
        if result["tool"] in {"run_tests", "get_test_result"}:
            if isinstance(result.get("data"), dict) and result["data"].get("total_test_results"):
                fingerprint = digest(result["data"])
                progress |= fingerprint != self.state.get("execution_fingerprint")
                self.state["execution_fingerprint"] = fingerprint
        if result["tool"] == "update_plan" and result["status"] == "ok":
            fingerprint = digest(self.state["plan"])
            progress |= fingerprint != self.state.get("plan_fingerprint")
            self.state["plan_fingerprint"] = fingerprint
        count = 0 if progress and result["status"] != "cached" else self.state["no_progress"] + 1
        feedback = assess_observation(self.state["plan"], result)["feedback"]
        observations = self.state.get("observations_since_plan", 0)
        if result["status"] == "ok" and result["tool"] not in {"update_plan", "finish"}:
            observations += 1
        replan = (
            self.state["features"]["planning"]
            and not self.state["features"]["single_shot"]
            and self.state.get("plan_revision_count", 0) == 0
            and result["tool"] != "update_plan"
            and result["status"] == "ok"
            and (observations >= 2 or result["tool"] == "run_tests")
            and self.usage()["decisions"] < self.state["budget"]["decisions"] - 1
        )
        self.save(
            evidence_seen=sorted(seen | evidence),
            graph_facts_seen=sorted(facts_seen | facts),
            source_content_seen=sorted(content_seen),
            artifact_content_seen=sorted(artifact_seen),
            no_progress=count,
            feedback=feedback,
            assessment=counterexample_checks(self.report, self.state["plan"]),
            observations_since_plan=observations,
            replan_pending=replan,
        )
        if result["status"] == "error":
            if result["retryable"] and self.state["repairs"] < 1 and not self.state["features"]["single_shot"]:
                self.save(repairs=self.state["repairs"] + 1, phase="investigate")
            else:
                self.save(phase="synthesize", reason=result["error_code"])
        elif count >= 2:
            self.save(
                phase="investigate",
                reason="no_new_evidence",
                finish_only=True,
                feedback={
                    "instruction": "No new evidence from two actions. Finish with supported claims and explicit unknowns."
                },
            )
        else:
            self.save(phase="investigate")

    def _synthesize(self):
        # This is an explicit partial fallback, not a fabricated model answer.
        if not self.state.get("answer"):
            self.state["answer"] = {
                "summary": "Investigation stopped before a supported final answer was produced.",
                "claims": [],
                "execution_refs": [],
                "execution_observations": [],
                "unknowns": [self.state.get("reason") or "unresolved_evidence"],
                "next_steps": ["Inspect the retained evidence, execution records and investigation trace"],
                "completeness": "inconclusive",
                "reference_validation": "not_applicable",
                "semantic_validation": "not_independently_reviewed",
                "limitations": self.report["limitations"],
            }
        self.save(phase="done")

    def _run_explicit(self):
        for _ in range(100):
            if self.state["phase"] in STOPPED:
                return
            self.step()
        self.save(phase="synthesize", reason="transition_limit")
        self.step()

    def _run_langgraph(self):
        try:
            from langgraph.checkpoint.sqlite import SqliteSaver
            from langgraph.graph import END, START, StateGraph
            from langgraph.types import Command, interrupt
            from langsmith import tracing_context
        except ImportError as exc:
            raise RepoScopeError("agent_backend_unavailable", "Install the optional agent extra for LangGraph") from exc

        def pointer():
            state = self.journal.load(self.run_id)
            self.state = state
            return {"run_id": self.run_id, "phase": state["phase"], "version": state["version"]}

        def advance(expected_phase):
            def node(control):
                # Journal may be ahead of the framework checkpoint after a crash.
                # Route to its authoritative phase without repeating the old node.
                if self.journal.load(self.run_id)["phase"] == expected_phase:
                    self.step()
                return pointer()

            return node

        def await_input(control):
            state = self.journal.load(self.run_id)
            if state["phase"] == "await_input":
                interrupt({"run_id": self.run_id, "approval": state["approval"], "version": state["version"]})
            return pointer()

        def route(control):
            phase = control["phase"]
            return END if phase in STOPPED - {"await_input"} else phase

        graph = StateGraph(ControlPointer)
        phases = ("plan", "investigate", "act", "assess", "review", "synthesize")
        for phase in phases:
            graph.add_node(phase, advance(phase))
        graph.add_node("await_input", await_input)
        routes = {phase: phase for phase in (*phases, "await_input")}
        routes[END] = END
        graph.add_conditional_edges(START, route, routes)
        for phase in (*phases, "await_input"):
            graph.add_conditional_edges(phase, route, routes)
        with SqliteSaver.from_conn_string(str(self.store.settings.home / "agent-checkpoints.sqlite3")) as saver:
            compiled = graph.compile(checkpointer=saver)
            config = {"configurable": {"thread_id": self.run_id}, "recursion_limit": 100}
            checkpoint = compiled.get_state(config)
            if checkpoint.values and checkpoint.next:
                pending_interrupt = any(task.interrupts for task in checkpoint.tasks)
                value = (
                    Command(resume={"version": self.state["version"]})
                    if pending_interrupt and self.state["phase"] != "await_input"
                    else None
                )
            else:
                value = pointer()
            # RepoScope traces are local unless its explicit OTLP export command is used.
            with tracing_context(enabled=False):
                compiled.invoke(value, config)
            pointer()

    def run(self):
        if self.state["phase"] not in STOPPED or self.state["phase"] == "await_input":
            if self.state["backend"] == "langgraph":
                self._run_langgraph()
            else:
                self._run_explicit()
        self.refresh_report()
        self.save()
        report = deepcopy(self.report)
        report["revision"] += 1
        if self.state.get("answer"):
            report["agent_answer"] = self.state["answer"]
        report["tool_calls"] = [
            {
                "id": row["call_id"],
                "tool": row["tool"],
                "arguments": row["arguments"],
                "summary": row["summary"],
                "result": row["result"],
            }
            for row in self.state["history"]
        ]
        for limitation in self.state["retrieval"]["limitations"]:
            if limitation not in report["limitations"]:
                report["limitations"].append(limitation)
        if self.state["reason"] and self.state["reason"] != "model_finished":
            limitation = "Agent investigation incomplete: " + self.state["reason"]
            if limitation not in report["limitations"]:
                report["limitations"].append(limitation)
        report["metadata"]["agent"] = {
            "backend": self.state["backend"],
            "model": self.provider.model,
            "mode": getattr(self.provider, "mode", "json"),
            "phase": self.state["phase"],
            "checkpoint_version": self.state["version"],
            "completion_reason": self.state["reason"],
            "usage": self.usage(),
            "manifest_hash": digest(self.state["manifest"]),
            "manifest": self.state["manifest"],
            "plan": self.state["plan"],
            "plan_origin": self.state.get("plan_origin"),
            "plan_revision_count": self.state.get("plan_revision_count", 0),
            "assessment": self.state.get("assessment"),
            "semantic_review": self.state.get("semantic_review", {"status": "not_requested"}),
            "context_packing": self.state["packing"],
            "approval": self.state.get("approval"),
            "prompt_version": PROMPT_VERSION,
            "parent_run_id": self.state.get("parent_run_id"),
            "reference_handles": self.state.get("references", {}),
        }
        from reposcope.agent.events import configured_prices, estimate_cost

        try:
            report["metadata"]["agent"]["estimated_cost"] = estimate_cost(
                self.usage(), self.provider.model, configured_prices(self.store)
            )
        except RepoScopeError as exc:
            report["metadata"]["agent"]["estimated_cost"] = {"amount": None, "reason": exc.code}
        self.journal.event(
            self.run_id, self.state["phase"], "run_yielded", reason=self.state["reason"], usage=self.usage()
        )
        return report
