import json
import threading
import time
import uuid
from pathlib import Path

from reposcope.agent.controller import Controller
from reposcope.analysis.impact import analyze
from reposcope.analysis.planning import select_test_plan
from reposcope.config import RepoScopeError
from reposcope.execution.comparison import compare_results
from reposcope.indexing.parser import build_snapshot
from reposcope.limitations import (
    BASE_COVERAGE_INFORMED,
    COLLECTION_FAILED_PREFIX,
    COVERAGE_UNAVAILABLE,
    PASSING_TESTS_CAVEAT,
    TEST_WORK_STOPPED_PREFIX,
    TESTS_COLLECTED_PENDING,
    TESTS_NOT_COLLECTED,
    add,
    discard,
)
from reposcope.reports.render import validate_report
from reposcope.repository.git import comparison, resolve


class Worker:
    def __init__(self, store):
        self.store = store
        self.owner = uuid.uuid4().hex

    def once(self):
        jid = self.store.claim(self.owner)
        if not jid:
            self.recover_interrupted()
            return False
        stop = threading.Event()
        deadline = time.monotonic() + self.store.settings.job_seconds

        def pulse():
            while not stop.wait(5):
                self.store.heartbeat(jid, self.owner)

        def stop_reason():
            job = self.store.job(jid)
            if job["owner"] != self.owner:
                return "interrupted"
            if job["cancel"]:
                return "cancelled"
            if time.monotonic() > deadline:
                return "budget_exceeded"
            return None

        def cancelled():
            return stop_reason() is not None

        thread = threading.Thread(target=pulse, daemon=True)
        thread.start()
        try:
            self.recover_interrupted()
            job = self.store.job(jid)
            p = job["payload"]
            if job["kind"] == "test":
                result = self.tests(jid, p, cancelled, stop_reason)
            else:
                repo = self.store.get("repositories", p["repo_id"])
                root = Path(repo["path"])
                if job["kind"] == "snapshot":
                    snap = build_snapshot(self.store, repo, resolve(root, p["commit"]), cancelled=cancelled)
                    result = {"snapshot_id": snap.snapshot_id, "status": snap.status, "stats": snap.stats}
                else:
                    from reposcope.agent.state import AgentJournal

                    resumable = p.get("agent") and p.get("agent_backend", "legacy") != "legacy"
                    existing_state = AgentJournal(self.store).load(jid) if resumable else None
                    if existing_state and job["report"]:
                        from reposcope.jobs.recovery import reconcile_validation

                        reconcile_validation(self.store, jid, self.owner)
                        result = self.store.job(jid)["report"]
                    else:
                        b, h = comparison(root, p["base"], p["head"], p.get("mode", "direct"))
                        base = build_snapshot(self.store, repo, b, cancelled=cancelled)
                        if cancelled():
                            raise RepoScopeError("cancelled", "Cancelled during preparation")
                        head = build_snapshot(self.store, repo, h, cancelled=cancelled)
                        self.store.update(jid, "analyzing", "Comparing both immutable snapshots", owner=self.owner)
                        result = analyze(
                            self.store, repo, base, head, jid, p.get("mode", "direct"), p.get("question", "")
                        )
                        self.store.update(
                            jid, "analyzing", "Deterministic report saved", result=result, owner=self.owner
                        )

                    runtime = None

                    def execute_validation():
                        validation_cancelled = runtime.validation_cancelled if runtime is not None else cancelled
                        validation_payload = {"run_id": jid, "plan_id": result["test_plan"]["plan_id"]}
                        if runtime is not None and runtime.current_validation_scope:
                            validation_payload["expected_profile_hash"] = runtime.current_validation_scope[
                                "profile_hash"
                            ]

                        def validation_stop_reason():
                            return stop_reason() or ("budget_exceeded" if validation_cancelled() else None)

                        self.tests(
                            jid,
                            validation_payload,
                            validation_cancelled,
                            validation_stop_reason,
                        )
                        self.store.update(jid, "analyzing", "Validation feedback saved", owner=self.owner)

                    if p.get("agent") and not cancelled():
                        self.store.update(jid, "retrieving", "Looking up evidence gaps", owner=self.owner)
                        if resumable:
                            from reposcope.agent.runtime import AgentRuntime

                            runtime = AgentRuntime(
                                self.store,
                                result,
                                test_executor=execute_validation,
                                allow_tests=p.get("allow_tests", False),
                                backend=p["agent_backend"],
                                cancelled=cancelled,
                                stop_reason=stop_reason,
                            )
                            result = runtime.run()
                            phase = result["metadata"]["agent"]["phase"]
                            if phase in {"await_input", "needs_attention"}:
                                result = validate_report(self.store, result)
                                self.store.update(
                                    jid,
                                    "awaiting_input" if phase == "await_input" else "needs_attention",
                                    "Investigation saved; worker released",
                                    result=result,
                                    owner=self.owner,
                                )
                                self.store.release(jid, self.owner)
                                return True
                        else:
                            result = Controller(
                                self.store, result, test_executor=execute_validation if p.get("allow_tests") else None
                            ).run(cancelled)
                    elif p.get("allow_tests") and not cancelled():
                        execute_validation()
                        result = self.store.job(jid)["report"]
                    result = validate_report(self.store, result)
            reason = stop_reason()
            if reason:
                result.update(status=reason, completeness="partial")
            self.store.update(
                jid,
                "cancelled"
                if reason == "cancelled"
                else "interrupted"
                if reason == "interrupted"
                else "failed"
                if reason
                else "completed",
                result=result,
                owner=self.owner,
                error=json.dumps({"code": reason, "message": "Execution stopped: " + reason, "retryable": False})
                if reason
                else None,
            )
        except Exception as exc:
            reason = stop_reason()
            code = reason or (exc.code if isinstance(exc, RepoScopeError) else "internal_error")
            self.store.update(
                jid,
                "cancelled" if code == "cancelled" else "interrupted" if code == "interrupted" else "failed",
                error=json.dumps({"code": code, "message": str(exc)[:2000], "retryable": False}),
                owner=self.owner,
            )
        finally:
            stop.set()
            thread.join(timeout=1)
        return True

    def recover_interrupted(self):
        from reposcope.execution.runner import TestRunner

        runner = TestRunner(self.store)
        for jid in self.store.pending_recoveries():
            results = []
            for suffix in ("-collect-head", "-collect-base", "-head", "-base"):
                try:
                    results.append(runner.recover(jid + suffix))
                except RepoScopeError as exc:
                    if exc.code != "not_found":
                        raise
            needs_attention = any(result.get("cleanup_status") == "unconfirmed" for result in results)
            self.store.finish_recovery(
                jid,
                "needs_attention" if needs_attention else "completed",
                results,
                "Container cleanup unconfirmed; administrator attention required"
                if needs_attention
                else "Known execution identities reconciled; no tests resubmitted",
            )

    def select_plan(self, report, base, head, collection, base_collection):
        """Compatibility entry for frozen evidence runners; selection logic lives in analysis.planning."""
        return select_test_plan(
            report,
            base,
            head,
            collection,
            base_collection,
            self.store.list("coverage"),
            self.store.settings.test_seconds,
        )

    def tests(self, jid, payload, cancelled, stop_reason=None):
        from reposcope.execution.runner import TestRunner

        run_id = payload["run_id"]
        original = self.store.job(run_id)
        report = original["report"]
        if not report or report["test_plan"]["plan_id"] != payload["plan_id"]:
            raise RepoScopeError("invalid_plan", "Test plan is no longer current")
        repo = self.store.get("repositories", report["repo_id"])
        runner = TestRunner(self.store)
        if payload.get("expected_profile_hash"):
            from reposcope.models import digest

            frozen_profile = runner.profile(repo)
            if digest(frozen_profile) != payload["expected_profile_hash"]:
                raise RepoScopeError("execution_scope_changed", "Execution profile changed after authorization")
            # Every collection/run in this validation uses exactly this authorized profile.
            runner.profile = lambda _repo: frozen_profile
        base, head = (self.store.snapshot(report[s]["snapshot_id"]) for s in ["base", "head"])
        self.store.update(jid, "testing", "Collecting tests in the registered isolated environment", owner=self.owner)
        collection = runner.collect(head, repo, jid + "-collect-head", cancelled)
        if collection["status"] == "completed":
            discard(
                report,
                TESTS_NOT_COLLECTED,
                TESTS_COLLECTED_PENDING,
                prefixes=(COLLECTION_FAILED_PREFIX,),
            )
            add(report, TESTS_COLLECTED_PENDING)
        report["executions"].append({"execution_id": jid, "kind": "collection", **collection})
        if collection["status"] not in {"completed", "collected", "passed"}:
            add(report, COLLECTION_FAILED_PREFIX + collection["status"])
            report["test_plan"]["status"] = collection["status"]
        elif not cancelled():
            base_collection = runner.collect(base, repo, jid + "-collect-base", cancelled)
            report["executions"].append({"kind": "collection", **base_collection})
            selection = select_test_plan(
                report,
                base,
                head,
                collection,
                base_collection,
                self.store.list("coverage"),
                self.store.settings.test_seconds,
            )
            nodes = selection["nodeids"]
            report["test_plan"].update(selection, status="collected")
            if selection.get("coverage_evidence_ids"):
                discard(report, COVERAGE_UNAVAILABLE)
                add(report, BASE_COVERAGE_INFORMED)
            common = (
                sorted(set(nodes).intersection(base_collection.get("nodeids", [])))
                if base_collection.get("status") == "completed"
                else []
            )
            head_result = (
                runner.run(head, repo, nodes, jid + "-head", cancelled)
                if nodes and not cancelled()
                else {"status": "not_run", "results": []}
            )
            base_result = (
                runner.run(base, repo, common, jid + "-base", cancelled)
                if common and not cancelled()
                else {"status": "not_run", "results": []}
            )
            comparison_result = compare_results(
                base_result,
                head_result,
                set(base_collection.get("nodeids", [])) if base_collection.get("status") == "completed" else None,
            )
            report["executions"].append(
                {
                    "execution_id": jid,
                    "kind": "comparison",
                    "base": base_result,
                    "head": head_result,
                    "comparison": comparison_result,
                }
            )
            report["test_plan"]["status"] = head_result["status"]
            if head_result["status"] == "completed":
                discard(report, TESTS_COLLECTED_PENDING)
            add(report, PASSING_TESTS_CAVEAT)
        if cancelled():
            reason = (
                stop_reason() if stop_reason else "cancelled" if self.store.job(jid)["cancel"] else "budget_exceeded"
            )
            report["test_plan"]["status"] = reason
            add(report, TEST_WORK_STOPPED_PREFIX + reason)
        if self.store.job(jid)["owner"] not in {None, self.owner}:
            raise RepoScopeError("interrupted", "Worker no longer owns task")
        if self.store.job(jid)["state"] == "interrupted":
            raise RepoScopeError("interrupted", "Task lease expired")
        report["revision"] += 1
        report = validate_report(self.store, report)
        self.store.update(run_id, original["state"], "Test evidence appended as new report revision", result=report)
        return {"execution_id": jid, "analysis_id": run_id, "status": report["test_plan"]["status"]}

    def run(self):
        while True:
            if not self.once():
                time.sleep(0.5)
