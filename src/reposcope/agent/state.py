"""Transactional Agent journal. Checkpoints reference this authority, never replace it."""

import json
import time

from reposcope.config import RepoScopeError
from reposcope.models import digest


def tool_count(rows):
    return sum(
        1 + (json.loads(row["result"]) if row["result"] else {}).get("replayed_unknown_attempts", 0)
        for row in rows
        if row["kind"] in {"tool", "validation"}
    )


class AgentJournal:
    def __init__(self, store):
        self.store = store
        with store.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS agent_runs (
                    run_id TEXT PRIMARY KEY, version INTEGER NOT NULL, data TEXT NOT NULL, updated REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS agent_actions (
                    action_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, kind TEXT NOT NULL,
                    status TEXT NOT NULL, request TEXT NOT NULL, result TEXT,
                    reserved_tokens INTEGER NOT NULL DEFAULT 0, charged_tokens INTEGER NOT NULL DEFAULT 0,
                    elapsed REAL NOT NULL DEFAULT 0, created REAL NOT NULL, updated REAL NOT NULL);
                CREATE INDEX IF NOT EXISTS agent_actions_run ON agent_actions(run_id, created);
                CREATE TABLE IF NOT EXISTS agent_artifacts (
                    artifact_id TEXT NOT NULL, run_id TEXT NOT NULL, data TEXT NOT NULL,
                    PRIMARY KEY (artifact_id, run_id));
            """)

    def load(self, run_id):
        with self.store.connect() as db:
            row = db.execute("SELECT version,data FROM agent_runs WHERE run_id=?", (run_id,)).fetchone()
        return {**json.loads(row["data"]), "version": row["version"]} if row else None

    def create(self, run_id, data):
        with self.store.connect() as db:
            db.execute("INSERT OR IGNORE INTO agent_runs VALUES(?,?,?,?)", (run_id, 1, json.dumps(data), time.time()))
        return self.load(run_id)

    def save(self, run_id, state, expected_version):
        data = {key: value for key, value in state.items() if key != "version"}
        with self.store.connect() as db:
            cursor = db.execute(
                "UPDATE agent_runs SET data=?,version=version+1,updated=? WHERE run_id=? AND version=?",
                (json.dumps(data), time.time(), run_id, expected_version),
            )
            if cursor.rowcount != 1:
                raise RepoScopeError("agent_state_conflict", "Investigation state changed concurrently")
        return {**data, "version": expected_version + 1}

    def event(self, run_id, phase, kind, **fields):
        payload = {"type": "agent", "state": phase, "kind": kind, "timestamp": time.time(), **fields}
        with self.store.connect() as db:
            db.execute("INSERT INTO events(job_id,data) VALUES(?,?)", (run_id, json.dumps(payload)))

    def action(self, action_id):
        with self.store.connect() as db:
            row = db.execute("SELECT * FROM agent_actions WHERE action_id=?", (action_id,)).fetchone()
        if not row:
            return None
        result = dict(row)
        result["request"] = json.loads(result["request"])
        result["result"] = json.loads(result["result"]) if result["result"] else None
        return result

    def actions(self, run_id):
        with self.store.connect() as db:
            ids = [
                row[0]
                for row in db.execute(
                    "SELECT action_id FROM agent_actions WHERE run_id=? ORDER BY created,action_id", (run_id,)
                )
            ]
        return [self.action(action_id) for action_id in ids]

    def usage(self, run_id):
        with self.store.connect() as db:
            rows = db.execute(
                "SELECT kind,status,charged_tokens,elapsed,result FROM agent_actions WHERE run_id=?", (run_id,)
            ).fetchall()
            state = db.execute("SELECT data FROM agent_runs WHERE run_id=?", (run_id,)).fetchone()
        overhead = json.loads(state[0]).get("overhead_seconds", 0) if state else 0
        usage = {
            "charged_tokens": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "unknown_usage": 0,
            "decisions": 0,
            "tools": 0,
            "active_seconds": 0.0,
            "action_seconds": 0.0,
            "overhead_seconds": overhead,
        }
        for row in rows:
            usage["charged_tokens"] += row["charged_tokens"]
            usage["active_seconds"] += row["elapsed"]
            if row["kind"] == "model":
                usage["decisions"] += 1
                receipt = json.loads(row["result"]) if row["result"] else {}
                tokens = receipt.get("usage")
                if tokens is None:
                    usage["unknown_usage"] += 1
                else:
                    usage["input_tokens"] += tokens["prompt_tokens"]
                    usage["output_tokens"] += tokens["completion_tokens"]
            elif row["kind"] in {"tool", "validation"}:
                usage["tools"] += 1 + (json.loads(row["result"]) if row["result"] else {}).get(
                    "replayed_unknown_attempts", 0
                )
        usage["action_seconds"] = usage["active_seconds"]
        usage["active_seconds"] += overhead
        return usage

    def reserve(self, run_id, action_id, kind, request, budget, tokens=0, seconds=0):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT request FROM agent_actions WHERE action_id=?", (action_id,)).fetchone()
            if prior:
                if json.loads(prior[0]) != request:
                    raise RepoScopeError("agent_action_conflict", "Action identity was reused with different inputs")
                return False
            rows = db.execute(
                "SELECT kind,charged_tokens,elapsed,result FROM agent_actions WHERE run_id=?", (run_id,)
            ).fetchall()
            state = db.execute("SELECT data FROM agent_runs WHERE run_id=?", (run_id,)).fetchone()
            overhead = json.loads(state[0]).get("overhead_seconds", 0) if state else 0
            if sum(row["charged_tokens"] for row in rows) + tokens > budget["tokens"]:
                raise RepoScopeError("budget_exceeded", "Cumulative model budget exhausted")
            if sum(row["elapsed"] for row in rows) + overhead + seconds > budget["active_seconds"]:
                raise RepoScopeError("budget_exceeded", "Cumulative active-time budget exhausted")
            if kind == "model" and sum(row["kind"] == "model" for row in rows) >= budget["decisions"]:
                raise RepoScopeError("decision_limit", "Model decision budget exhausted")
            if kind in {"tool", "validation"} and tool_count(rows) >= budget["tools"]:
                raise RepoScopeError("tool_limit", "Tool budget exhausted")
            if kind == "validation" and any(row["kind"] == "validation" for row in rows):
                raise RepoScopeError("validation_limit", "One base/head validation is allowed")
            now = time.time()
            db.execute(
                "INSERT INTO agent_actions VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (action_id, run_id, kind, "reserved", json.dumps(request), None, tokens, tokens, seconds, now, now),
            )
        return True

    def reserve_read_replay(self, action_id, budget, seconds):
        """One uncertain read may be replayed; retain its previous time reservation."""
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            action = db.execute("SELECT * FROM agent_actions WHERE action_id=?", (action_id,)).fetchone()
            if not action or action["kind"] != "tool" or action["status"] != "reserved":
                raise RepoScopeError("agent_action_conflict", "Only an uncertain read can be replayed")
            prior = json.loads(action["result"]) if action["result"] else {}
            if prior.get("replayed_unknown_attempts", 0):
                raise RepoScopeError("recovery_attempt_limit", "The uncertain read was already replayed once")
            rows = db.execute("SELECT * FROM agent_actions WHERE run_id=?", (action["run_id"],)).fetchall()
            state = db.execute("SELECT data FROM agent_runs WHERE run_id=?", (action["run_id"],)).fetchone()
            overhead = json.loads(state[0]).get("overhead_seconds", 0) if state else 0
            if (
                tool_count(rows) >= budget["tools"]
                or sum(row["elapsed"] for row in rows) + overhead + seconds > budget["active_seconds"]
            ):
                raise RepoScopeError("budget_exceeded", "Read recovery cannot reset the time or tool budget")
            db.execute(
                "UPDATE agent_actions SET result=?,elapsed=elapsed+?,updated=? WHERE action_id=?",
                (json.dumps({"replayed_unknown_attempts": 1}), seconds, time.time(), action_id),
            )
            return action["elapsed"]

    def settle(self, action_id, result, elapsed, status="completed"):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM agent_actions WHERE action_id=?", (action_id,)).fetchone()
            if not row or row["status"] != "reserved":
                raise RepoScopeError("agent_action_conflict", "Only a reserved action may be settled")
            tokens = result.get("usage") if row["kind"] == "model" else None
            charged = (
                (tokens["prompt_tokens"] + tokens["completion_tokens"])
                if tokens is not None
                else row["reserved_tokens"]
            )
            db.execute(
                "UPDATE agent_actions SET status=?,result=?,charged_tokens=?,elapsed=?,updated=? WHERE action_id=?",
                (status, json.dumps(result), charged, elapsed, time.time(), action_id),
            )

    def artifact(self, run_id, data):
        artifact_id = digest(data)
        with self.store.connect() as db:
            db.execute("INSERT OR IGNORE INTO agent_artifacts VALUES(?,?,?)", (artifact_id, run_id, json.dumps(data)))
        return artifact_id

    def read_artifact(self, run_id, artifact_id):
        with self.store.connect() as db:
            row = db.execute(
                "SELECT data FROM agent_artifacts WHERE artifact_id=? AND run_id=?", (artifact_id, run_id)
            ).fetchone()
        if not row:
            raise RepoScopeError("not_found", "Unknown artifact in this investigation")
        data = json.loads(row[0])
        if digest(data) != artifact_id:
            raise RepoScopeError("invalid_artifact", "Stored result hash mismatch")
        return data

    def state_and_artifact(self, run_id, artifact_id):
        """Read the run checkpoint and one verified artifact from the same snapshot."""
        with self.store.connect() as db:
            state = db.execute("SELECT data FROM agent_runs WHERE run_id=?", (run_id,)).fetchone()
            artifact = db.execute(
                "SELECT data FROM agent_artifacts WHERE artifact_id=? AND run_id=?", (artifact_id, run_id)
            ).fetchone()
        if state is None or artifact is None:
            return None, None
        data = json.loads(artifact[0])
        if digest(data) != artifact_id:
            raise RepoScopeError("invalid_artifact", "Stored result hash mismatch")
        return json.loads(state[0]), data

    def resume(self, run_id, request):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM agent_runs WHERE run_id=?", (run_id,)).fetchone()
            job = db.execute("SELECT * FROM jobs WHERE id=?", (run_id,)).fetchone()
            if not row or not job:
                raise RepoScopeError("not_found", "Unknown investigation")
            state = json.loads(row["data"])
            if row["version"] != request.version or job["state"] not in {
                "awaiting_input",
                "interrupted",
                "needs_attention",
            }:
                raise RepoScopeError("agent_state_conflict", "This checkpoint cannot be resumed")
            if job["cancel"]:
                raise RepoScopeError("cancelled", "Cancelled investigations cannot be resumed")
            pending = state.get("approval")
            if state["phase"] == "await_input":
                if (
                    request.action not in {"approve", "deny"}
                    or not pending
                    or request.scope_hash != pending["scope_hash"]
                ):
                    raise RepoScopeError("invalid_approval", "Approval must match the pending scope")
                if pending["expires_at"] <= time.time():
                    raise RepoScopeError("approval_expired", "Pending approval has expired")
                pending["status"] = "approved" if request.action == "approve" else "denied"
                pending["resolved_at"] = time.time()
                state["phase"] = "act" if request.action == "approve" else "synthesize"
                if request.action == "deny":
                    state["reason"] = "validation_denied"
            elif request.action != "continue":
                raise RepoScopeError("invalid_resume", "Interrupted investigations require continue")
            elif state["phase"] == "needs_attention":
                if state.get("reason") in {"execution_result_unknown", "read_action_in_flight"}:
                    state["phase"], state["reason"] = "act", None
                elif state.get("reason") != "model_response_unknown":
                    raise RepoScopeError(
                        "execution_reconciliation_required", "An uncertain execution must be reconciled first"
                    )
                else:
                    # A late receipt can now be consumed. Only abandon still-unknown requests.
                    cursor = db.execute(
                        "UPDATE agent_actions SET status='abandoned',result=?,updated=? "
                        "WHERE run_id=? AND kind='model' AND status='reserved'",
                        (json.dumps({"usage": None, "error_code": "model_response_unknown"}), time.time(), run_id),
                    )
                    if cursor.rowcount:
                        state["model_index"] += 1
                    state["phase"], state["reason"] = "investigate", None
            elif state["phase"] == "interrupted":
                state["phase"] = state.get("resume_phase", "investigate")
                state["reason"] = None
            state["resumed_at"] = time.time()
            if state.get("wait_started_at"):
                state["wait_seconds"] = state.get("wait_seconds", 0) + time.time() - state.pop("wait_started_at")
            db.execute(
                "UPDATE agent_runs SET data=?,version=version+1,updated=? WHERE run_id=?",
                (json.dumps(state), time.time(), run_id),
            )
            db.execute(
                "UPDATE jobs SET state='queued',owner=NULL,lease=NULL,error=NULL,updated=? WHERE id=?",
                (time.time(), run_id),
            )
            self.store.record_event(db, run_id, "queued", "Investigation resumed from its durable checkpoint")
        return self.load(run_id)
