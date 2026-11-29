"""Single-machine transactional metadata, snapshots and durable jobs."""

import json
import sqlite3
import time
import uuid
from contextlib import contextmanager

from reposcope.config import RepoScopeError, Settings
from reposcope.evidence import build_and_put
from reposcope.lifecycle import TERMINAL_JOB_STATES
from reposcope.models import Snapshot, digest


class Store:
    def __init__(self, settings: Settings):
        self.settings = settings
        settings.home.mkdir(parents=True, exist_ok=True)
        self.path = settings.home / "reposcope.sqlite3"
        with self.connect() as db:
            db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS repositories(id TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS snapshots(id TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS ast_cache(id TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS resolution_cache(id TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS evidence(id TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, kind TEXT, state TEXT, payload TEXT,
              result TEXT, error TEXT, key TEXT UNIQUE, created REAL, updated REAL,
              owner TEXT, lease REAL, cancel INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT, data TEXT);
            CREATE TABLE IF NOT EXISTS revisions(run_id TEXT, revision INTEGER, data TEXT, PRIMARY KEY(run_id,revision));
            CREATE TABLE IF NOT EXISTS tool_calls(id TEXT PRIMARY KEY, run_id TEXT, data TEXT);
            CREATE TABLE IF NOT EXISTS coverage(id TEXT PRIMARY KEY, data TEXT);
            CREATE TABLE IF NOT EXISTS recovery(job_id TEXT PRIMARY KEY, state TEXT, data TEXT);
            CREATE TABLE IF NOT EXISTS index_publications(id TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS active_indexes(repo_id TEXT, profile TEXT, publication_id TEXT NOT NULL,
              PRIMARY KEY(repo_id,profile));
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def put(self, table, key, value):
        assert table in {"repositories", "snapshots", "ast_cache", "resolution_cache", "evidence", "coverage"}
        data = value.model_dump() if hasattr(value, "model_dump") else value
        with self.connect() as db:
            db.execute(f"INSERT OR REPLACE INTO {table}(id,data) VALUES(?,?)", (key, json.dumps(data)))

    def get(self, table, key):
        assert table in {"repositories", "snapshots", "ast_cache", "resolution_cache", "evidence", "coverage"}
        with self.connect() as db:
            row = db.execute(f"SELECT data FROM {table} WHERE id=?", (key,)).fetchone()
        if not row:
            raise RepoScopeError("not_found", f"Unknown {table} identifier")
        return json.loads(row[0])

    def list(self, table):
        assert table in {"repositories", "snapshots", "coverage"}
        with self.connect() as db:
            return [json.loads(r[0]) for r in db.execute(f"SELECT data FROM {table} ORDER BY rowid DESC")]

    def snapshot(self, sid):
        return Snapshot.model_validate(self.get("snapshots", sid))

    def active_index(self, repo_id, profile):
        with self.connect() as db:
            row = db.execute(
                "SELECT p.data FROM active_indexes a JOIN index_publications p ON a.publication_id=p.id "
                "WHERE a.repo_id=? AND a.profile=?",
                (repo_id, profile),
            ).fetchone()
        return json.loads(row[0]) if row else None

    def publication(self, publication_id):
        with self.connect() as db:
            row = db.execute("SELECT data FROM index_publications WHERE id=?", (publication_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def find_publication(self, repo_id, profile, snapshot_id, model_configuration_hash):
        with self.connect() as db:
            row = db.execute(
                "SELECT data FROM index_publications "
                "WHERE json_extract(data,'$.repo_id')=? AND json_extract(data,'$.profile')=? "
                "AND json_extract(data,'$.snapshot.snapshot_id')=? "
                "AND json_extract(data,'$.model_configuration_hash')=? ORDER BY rowid DESC LIMIT 1",
                (repo_id, profile, snapshot_id, model_configuration_hash),
            ).fetchone()
        return json.loads(row[0]) if row else None

    def activate_index(self, record, previous_id):
        if record["publication_id"] != digest({k: v for k, v in record.items() if k != "publication_id"}):
            raise RepoScopeError("index_publication_invalid", "Publication content hash mismatch")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT publication_id FROM active_indexes WHERE repo_id=? AND profile=?",
                (record["repo_id"], record["profile"]),
            ).fetchone()
            if (row[0] if row else None) != previous_id:
                raise RepoScopeError("index_publication_conflict", "Published version changed during this build")
            db.execute(
                "INSERT OR IGNORE INTO index_publications VALUES(?,?)", (record["publication_id"], json.dumps(record))
            )
            db.execute(
                "INSERT OR REPLACE INTO active_indexes VALUES(?,?,?)",
                (record["repo_id"], record["profile"], record["publication_id"]),
            )

    def enqueue(self, kind, payload, key=None):
        now, jid = time.time(), uuid.uuid4().hex
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if key:
                row = db.execute("SELECT * FROM jobs WHERE key=?", (key,)).fetchone()
                if row:
                    if json.loads(row["payload"]) != payload or row["kind"] != kind:
                        raise RepoScopeError("idempotency_conflict", "Key already used with different input")
                    return row["id"]
            db.execute(
                "INSERT INTO jobs(id,kind,state,payload,key,created,updated) VALUES(?,?,?,?,?,?,?)",
                (jid, kind, "queued", json.dumps(payload), key, now, now),
            )
            self.record_event(db, jid, "queued", "Task queued")
        return jid

    def record_event(self, db, jid, state, message):
        """Append an event inside the caller's transaction."""
        db.execute(
            "INSERT INTO events(job_id,data) VALUES(?,?)", (jid, json.dumps({"state": state, "message": message}))
        )

    def job(self, jid):
        with self.connect() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
        if not row:
            raise RepoScopeError("not_found", "Unknown task")
        d = dict(row)
        d.update(run_id=d["id"], status=d["state"], payload=json.loads(d["payload"]))
        d["report"] = json.loads(d["result"]) if d["result"] else None
        return d

    def jobs(self):
        with self.connect() as db:
            ids = [
                r[0] for r in db.execute("SELECT id FROM jobs WHERE kind='analysis' ORDER BY created DESC LIMIT 100")
            ]
        return [self.job(jid) for jid in ids]

    def revision(self, run_id, revision):
        with self.connect() as db:
            row = db.execute("SELECT data FROM revisions WHERE run_id=? AND revision=?", (run_id, revision)).fetchone()
        return json.loads(row[0]) if row else None

    def test_jobs(self, run_id):
        with self.connect() as db:
            rows = db.execute(
                "SELECT id,state,payload FROM jobs WHERE kind='test' "
                "AND json_extract(payload,'$.run_id')=? ORDER BY created",
                (run_id,),
            ).fetchall()
        return [
            {"execution_id": row["id"], "status": row["state"], "attempt": json.loads(row["payload"]).get("attempt", 1)}
            for row in rows
        ]

    def claim(self, owner):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            now = time.time()
            # Test tasks are never automatically rerun after a lost worker lease.
            terminal = tuple(sorted(TERMINAL_JOB_STATES))
            stale = db.execute(
                "SELECT id,kind,cancel,payload FROM jobs WHERE lease<? "
                f"AND state NOT IN ({','.join('?' * len(terminal))},'queued')",
                (now, *terminal),
            ).fetchall()
            for row in stale:
                payload = json.loads(row["payload"])
                can_execute = (
                    row["kind"] == "test"
                    or payload.get("allow_tests", False)
                    or (payload.get("agent") and payload.get("agent_backend", "legacy") != "legacy")
                )
                state = "interrupted" if can_execute else "cancelled" if row["cancel"] else "queued"
                if can_execute:
                    db.execute("INSERT OR IGNORE INTO recovery VALUES(?,?,?)", (row["id"], "pending", "{}"))
                db.execute("UPDATE jobs SET state=?,owner=NULL,lease=NULL WHERE id=?", (state, row["id"]))
                self.record_event(db, row["id"], state, "Expired worker lease; previous execution is not resubmitted")
            row = db.execute(
                "SELECT id FROM jobs WHERE state='queued' AND cancel=0 ORDER BY created LIMIT 1"
            ).fetchone()
            if not row:
                return None
            db.execute(
                "UPDATE jobs SET state='preparing',owner=?,lease=?,updated=? WHERE id=?",
                (owner, now + self.settings.lease_seconds, now, row[0]),
            )
            self.record_event(db, row[0], "preparing", "Worker acquired task")
            return row[0]

    def heartbeat(self, jid, owner):
        with self.connect() as db:
            db.execute(
                "UPDATE jobs SET lease=? WHERE id=? AND owner=?",
                (time.time() + self.settings.lease_seconds, jid, owner),
            )

    def update(self, jid, state, message="", result=None, error=None, owner=None):
        with self.connect() as db:
            if owner is not None:
                db.execute("BEGIN IMMEDIATE")
                owned = db.execute("SELECT owner FROM jobs WHERE id=?", (jid,)).fetchone()
                if not owned or owned[0] != owner:
                    return False
            db.execute(
                "UPDATE jobs SET state=?,updated=?,result=COALESCE(?,result),error=? WHERE id=?",
                (state, time.time(), json.dumps(result) if result is not None else None, error, jid),
            )
            self.record_event(db, jid, state, message or state)
            if result and result.get("revision"):
                db.execute(
                    "INSERT OR REPLACE INTO revisions VALUES(?,?,?)", (jid, result["revision"], json.dumps(result))
                )

    def cancel(self, jid):
        job = self.job(jid)
        if job["state"] in TERMINAL_JOB_STATES:
            return
        with self.connect() as db:
            db.execute("UPDATE jobs SET cancel=1 WHERE id=?", (jid,))
            if job["state"] in {"queued", "awaiting_input", "needs_attention"}:
                db.execute("UPDATE jobs SET state='cancelled' WHERE id=?", (jid,))
            self.record_event(db, jid, "cancel_requested", "Cancellation requested; waiting for resource cleanup")

    def release(self, jid, owner):
        with self.connect() as db:
            db.execute("UPDATE jobs SET owner=NULL,lease=NULL WHERE id=? AND owner=?", (jid, owner))

    def pending_recoveries(self):
        with self.connect() as db:
            return [row[0] for row in db.execute("SELECT job_id FROM recovery WHERE state='pending'")]

    def finish_recovery(self, jid, state, data, message):
        with self.connect() as db:
            db.execute("UPDATE recovery SET state=?,data=? WHERE job_id=?", (state, json.dumps(data), jid))
            self.record_event(db, jid, "interrupted", message)

    def events(self, jid, after=0):
        with self.connect() as db:
            return [
                {"event_id": r[0], **json.loads(r[1])}
                for r in db.execute("SELECT id,data FROM events WHERE job_id=? AND id>? ORDER BY id", (jid, after))
            ]

    def backup(self, destination):
        """Copy the live database (including WAL state) to a new file."""
        with self.connect() as db, sqlite3.connect(destination) as target:
            db.backup(target)
        return str(destination)

    def migrate_reports(self, normalize, apply=False):
        """Normalize persisted analysis-job reports and revision documents.

        Dry-run is the default. Apply runs in one transaction; callers should
        stop workers and take a backup first. Invalid documents are reported and
        left unchanged rather than blocking other migrations.
        """
        with self.connect() as db:
            jobs = db.execute("SELECT id,result FROM jobs WHERE kind='analysis' AND result IS NOT NULL").fetchall()
            revisions = db.execute("SELECT run_id,revision,data FROM revisions").fetchall()
            updates, failures = [], []
            for row in jobs:
                try:
                    value = json.loads(row["result"])
                    changed = normalize(value)
                except Exception as exc:  # noqa: BLE001 - report corruption is data, not a crash
                    failures.append({"source": "job", "id": row["id"], "error": type(exc).__name__})
                    continue
                if changed != value:
                    updates.append(("job", row["id"], None, changed))
            for row in revisions:
                try:
                    value = json.loads(row["data"])
                    changed = normalize(value)
                except Exception as exc:  # noqa: BLE001
                    failures.append(
                        {
                            "source": "revision",
                            "id": row["run_id"],
                            "revision": row["revision"],
                            "error": type(exc).__name__,
                        }
                    )
                    continue
                if changed != value:
                    updates.append(("revision", row["run_id"], row["revision"], changed))
            if apply:
                for kind, key, revision, value in updates:
                    if kind == "job":
                        db.execute("UPDATE jobs SET result=? WHERE id=?", (json.dumps(value), key))
                    else:
                        db.execute(
                            "UPDATE revisions SET data=? WHERE run_id=? AND revision=?",
                            (json.dumps(value), key, revision),
                        )
        return {
            "mode": "apply" if apply else "dry-run",
            "scanned": len(jobs) + len(revisions),
            "documents_to_update": len(updates),
            "documents_updated": len(updates) if apply else 0,
            "failed": failures,
        }

    def tool_calls(self, run_id):
        with self.connect() as db:
            return [
                json.loads(row[0])
                for row in db.execute("SELECT data FROM tool_calls WHERE run_id=? ORDER BY rowid", (run_id,))
            ]

    def record_tool_call(self, key, run_id, row):
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO tool_calls VALUES(?,?,?)", (key, run_id, json.dumps(row)))

    def evidence(self, snapshot, symbol):
        evidence_id, _ = build_and_put(self, snapshot, symbol.path, symbol.start, symbol.end)
        return evidence_id
