import json
import time
from pathlib import Path

import typer

from reposcope.config import RepoScopeError, Settings
from reposcope.graph.store import Store
from reposcope.indexing.parser import build_snapshot, semantic_hash
from reposcope.jobs.submission import submit_tests
from reposcope.models import TestRunInput, digest
from reposcope.reports.render import export, validate_report
from reposcope.repository.git import comparison, resolve, validate_repository
from reposcope.retrieval.publication import publish_index, search_published
from reposcope.retrieval.search import Search

app = typer.Typer(help="RepoScope: fixed-commit Python change impact and regression evidence")


def store():
    return Store(Settings())


@app.command()
def register(path: Path, profile_id: str | None = None):
    s = store()
    root = validate_repository(str(path), s.settings)
    repo_id = digest(str(root))[:20]
    if profile_id is None:
        try:
            profile_id = s.get("repositories", repo_id).get("profile_id")
        except RepoScopeError as exc:
            if exc.code != "not_found":
                raise
    s.put("repositories", repo_id, {"repo_id": repo_id, "path": str(root), "name": root.name, "profile_id": profile_id})
    typer.echo(repo_id)


@app.command()
def index(repo_id: str, commit: str = "HEAD", full: bool = False):
    s = store()
    repo = s.get("repositories", repo_id)
    snap = build_snapshot(s, repo, resolve(Path(repo["path"]), commit), incremental=not full)
    typer.echo(
        json.dumps(
            {
                "snapshot_id": snap.snapshot_id,
                "status": snap.status,
                "stats": snap.stats,
                "semantic_hash": semantic_hash(snap),
            },
            indent=2,
        )
    )


@app.command()
def search(
    snapshot_id: str,
    query: str,
    limit: int = typer.Option(20, min=1, max=100),
    models: Path | None = typer.Option(
        None, exists=True, dir_okay=False, help="Pinned local model JSON manifest for strong retrieval"
    ),
):
    s = store()
    engine = Search(s.snapshot(snapshot_id), cache_root=s.settings.home / "vectors")
    if models is None:
        result = engine.query(query, limit)
    else:
        try:
            configuration = json.loads(models.read_text())
            if not isinstance(configuration, dict):
                raise ValueError("Model manifest must be a JSON object")
            result = engine.strong_query(query, configuration, limit)
        except (OSError, ValueError, RepoScopeError) as exc:
            typer.echo(
                json.dumps({"error": getattr(exc, "code", "invalid_model_manifest"), "message": str(exc)}), err=True
            )
            raise typer.Exit(1) from exc
    typer.echo(json.dumps(result, indent=2))


@app.command()
def callers(snapshot_id: str, symbol_id: str):
    snap = store().snapshot(snapshot_id)
    typer.echo(
        json.dumps(
            [e.model_dump() for e in snap.relations if e.target_id == symbol_id and e.relation_type == "CALLS"],
            indent=2,
        )
    )


@app.command("publish-index")
def publish_index_command(repo_id: str, commit: str = "HEAD", profile: str = "default", models: Path | None = None):
    s = store()
    repo = s.get("repositories", repo_id)
    snap = build_snapshot(s, repo, resolve(Path(repo["path"]), commit))
    result = publish_index(s, snap, profile, json.loads(models.read_text()) if models else None)
    typer.echo(json.dumps(result, indent=2))
    if not result["activated"]:
        raise typer.Exit(1)


@app.command("search-published")
def search_published_command(
    repo_id: str,
    query: str,
    profile: str = "default",
    models: Path | None = None,
    limit: int = typer.Option(20, min=1, max=100),
):
    result = search_published(
        store(), repo_id, query, profile, json.loads(models.read_text()) if models else None, limit
    )
    typer.echo(json.dumps(result, indent=2))


@app.command("analyze")
def analyze_command(
    repo_id: str,
    base: str,
    head: str = "HEAD",
    mode: str = "direct",
    output: Path | None = None,
    agent: bool = False,
    allow_tests: bool = False,
    agent_backend: str = "durable",
    question: str = "",
):
    s = store()
    repo = s.get("repositories", repo_id)
    if mode not in {"direct", "pr"}:
        raise typer.BadParameter("mode must be direct or pr")
    if agent_backend not in {"durable", "langgraph", "legacy"}:
        raise typer.BadParameter("agent-backend must be durable, langgraph, or legacy")
    b, h = comparison(Path(repo["path"]), base, head, mode)
    jid = s.enqueue(
        "analysis",
        {
            "repo_id": repo_id,
            "base": b,
            "head": h,
            "mode": mode,
            "question": question,
            "agent": agent,
            "agent_backend": agent_backend,
            "allow_tests": allow_tests,
        },
    )
    from reposcope.jobs.worker import Worker

    worker = Worker(s)
    while s.job(jid)["state"] not in {
        "completed",
        "failed",
        "cancelled",
        "interrupted",
        "awaiting_input",
        "needs_attention",
    }:
        worker.once()
    job = s.job(jid)
    if not job["report"]:
        typer.echo(job["error"])
        raise typer.Exit(1)
    content, _ = export(job["report"], "json")
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(content)
    typer.echo(content)


@app.command("agent-status")
def agent_status(run_id: str):
    from reposcope.agent.state import AgentJournal

    s = store()
    s.job(run_id)
    journal = AgentJournal(s)
    typer.echo(
        json.dumps({"state": journal.load(run_id), "usage": journal.usage(run_id)}, ensure_ascii=False, indent=2)
    )


@app.command("agent-resume")
def agent_resume(run_id: str, version: int, action: str = "continue", scope_hash: str | None = None):
    from reposcope.agent.contracts import ResumeInput
    from reposcope.agent.state import AgentJournal

    state = AgentJournal(store()).resume(run_id, ResumeInput(version=version, action=action, scope_hash=scope_hash))
    typer.echo(json.dumps({"run_id": run_id, "version": state["version"], "status": "queued"}))


@app.command("agent-replay")
def agent_replay(run_id: str, output: Path | None = None):
    from reposcope.agent.state import AgentJournal

    s = store()
    s.job(run_id)
    journal = AgentJournal(s)
    content = json.dumps(
        {
            "mode": "offline-recorded-events",
            "external_requests": 0,
            "state": journal.load(run_id),
            "actions": journal.actions(run_id),
            "events": [event for event in s.events(run_id) if event.get("type") == "agent"],
        },
        ensure_ascii=False,
        indent=2,
    )
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(content + "\n")
    typer.echo(content)


@app.command("agent-export-trace")
def agent_export_trace(run_id: str, output: Path, endpoint: str | None = None):
    from reposcope.agent.events import export_otlp, otlp_document

    document = otlp_document(store(), run_id)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(document, indent=2) + "\n")
    if endpoint:
        import os

        headers = json.loads(os.getenv("REPOSCOPE_OTLP_HEADERS", "{}"))
        result = export_otlp(document, endpoint, headers)
    else:
        result = {"status": "saved_locally", "external_requests": 0}
    typer.echo(json.dumps({**result, "output": str(output)}))


@app.command()
def worker():
    from reposcope.jobs.worker import Worker

    Worker(store()).run()


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8000):
    import uvicorn

    uvicorn.run("reposcope.api.app:app", host=host, port=port)


@app.command()
def verify(run_id: str):
    s = store()
    validate_report(s, s.job(run_id)["report"])
    typer.echo("Evidence checks passed")


@app.command("migrate-reports")
def migrate_reports(
    apply: bool = typer.Option(False, "--apply", help="Persist normalized reports after a backup; stop workers first"),
):
    from reposcope.report_schema import normalize

    s = store()
    preview = s.migrate_reports(normalize, apply=False)
    if not apply or not preview["documents_to_update"]:
        typer.echo(json.dumps(preview, ensure_ascii=False, indent=2))
        return
    backup = s.path.with_name(s.path.name + ".pre-report-migration-" + time.strftime("%Y%m%d%H%M%S"))
    s.backup(backup)
    result = s.migrate_reports(normalize, apply=True)
    typer.echo(json.dumps({**result, "backup": str(backup)}, ensure_ascii=False, indent=2))


@app.command()
def test(run_id: str, attempt: int = 1, reason: str | None = None):
    s = store()
    report = s.job(run_id)["report"]
    if not report:
        raise typer.BadParameter("Analysis report is not ready")
    jid = submit_tests(s, run_id, TestRunInput(plan_id=report["test_plan"]["plan_id"], attempt=attempt, reason=reason))
    typer.echo(json.dumps({"execution_id": jid, "message": "Run reposcope worker to execute"}))


@app.command()
def status(run_id: str):
    job = store().job(run_id)
    typer.echo(
        json.dumps(
            {"run_id": run_id, "status": job["state"], "error": job["error"], "report": job["report"]},
            ensure_ascii=False,
            indent=2,
        )
    )


@app.command()
def cancel(run_id: str):
    s = store()
    s.cancel(run_id)
    from reposcope.jobs.submission import test_attempts

    for row in test_attempts(s, run_id):
        s.cancel(row["execution_id"])
    typer.echo("Cancellation requested; check task status for cleanup completion")


@app.command("export")
def export_command(run_id: str, output: Path, format: str = "json"):
    report = store().job(run_id)["report"]
    if not report:
        raise typer.BadParameter("Analysis report is not ready")
    content, _ = export(report, format)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(content)
    typer.echo(str(output))


if __name__ == "__main__":
    app()
