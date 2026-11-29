import json
from pathlib import Path

import pytest

from reposcope.analysis.impact import analyze
from reposcope.config import RepoScopeError
from reposcope.indexing.parser import build_snapshot
from reposcope.report_schema import AnalysisReport, normalize
from reposcope.reports.render import validate_report
from reposcope.versions import REPORT_SCHEMA_VERSION


def make_report(store, git_repo):
    repo, commit, _ = git_repo
    base_sha = commit({"a.py": "def f():\n    return 1\n"})
    head_sha = commit({"a.py": "def f():\n    return 2\n"})
    store.put("repositories", repo["repo_id"], repo)
    base, head = (build_snapshot(store, repo, sha) for sha in (base_sha, head_sha))
    return analyze(store, repo, base, head, "schema-run", question="Explain the change")


def test_analysis_output_is_schema_versioned_and_roundtrips(store, git_repo):
    report = make_report(store, git_repo)
    assert report["schema_version"] == REPORT_SCHEMA_VERSION
    assert normalize(report) == report
    assert AnalysisReport.model_validate(report).run_id == "schema-run"


def test_legacy_report_migrates_without_losing_extensions(store, git_repo):
    report = make_report(store, git_repo)
    report["future_extension"] = {"kept": True}
    report["impacts"][0]["symbol"]["future_symbol_field"] = "kept"
    report["claims"][0]["future_claim_field"] = "kept"
    legacy = {key: value for key, value in report.items() if key != "schema_version"}
    normalized = normalize(legacy)
    assert normalized["schema_version"] == REPORT_SCHEMA_VERSION
    assert normalized["future_extension"] == {"kept": True}
    assert normalized["impacts"][0]["symbol"]["future_symbol_field"] == "kept"
    assert normalized["claims"][0]["future_claim_field"] == "kept"
    assert normalized["run_id"] == report["run_id"]


def test_validate_report_returns_normalized_document(store, git_repo):
    report = make_report(store, git_repo)
    report["future_extension"] = ["preserved"]
    validated = validate_report(store, report)
    assert validated["schema_version"] == REPORT_SCHEMA_VERSION
    assert validated["future_extension"] == ["preserved"]


def test_validate_report_rejects_schema_broken_document(store, git_repo):
    report = make_report(store, git_repo)
    report["base"] = {}
    with pytest.raises(RepoScopeError, match="schema validation"):
        validate_report(store, report)


@pytest.mark.parametrize("name", ["click-01.json", "fixture-04.json", "httpx-02.json"])
def test_archived_example_reports_migrate_without_field_loss(name):
    path = Path(__file__).resolve().parents[2] / "docs" / "examples" / name
    report = json.loads(path.read_text())
    normalized = normalize(report)
    assert set(normalized) - set(report) == {"schema_version"}
    for key, value in report.items():
        assert normalized[key] == value, key


def test_store_migration_is_dry_run_by_default_and_apply_normalizes(store):
    legacy = json.loads((Path(__file__).resolve().parents[2] / "docs/examples/click-01.json").read_text())
    legacy.pop("schema_version", None)
    jid = store.enqueue("analysis", {})
    store.update(jid, "completed", result=legacy)

    preview = store.migrate_reports(normalize, apply=False)
    assert preview["mode"] == "dry-run" and preview["documents_to_update"] >= 2
    assert "schema_version" not in store.job(jid)["report"]

    backup = store.path.with_name(store.path.name + ".backup")
    store.backup(backup)
    assert backup.exists()
    applied = store.migrate_reports(normalize, apply=True)
    assert applied["documents_updated"] >= 2
    assert store.job(jid)["report"]["schema_version"] == REPORT_SCHEMA_VERSION
    assert store.revision(jid, 1)["schema_version"] == REPORT_SCHEMA_VERSION


def test_store_migration_reports_invalid_documents_without_aborting(store):
    jid = store.enqueue("analysis", {})
    store.update(jid, "completed", result={"not": "a report"})
    result = store.migrate_reports(normalize, apply=False)
    assert any(failure["source"] == "job" and failure["id"] == jid for failure in result["failed"])


def test_migrate_reports_cli_backs_up_and_applies(store, monkeypatch):
    from typer.testing import CliRunner

    from reposcope.cli import app

    legacy = json.loads((Path(__file__).resolve().parents[2] / "docs/examples/click-01.json").read_text())
    legacy.pop("schema_version", None)
    jid = store.enqueue("analysis", {})
    store.update(jid, "completed", result=legacy)
    monkeypatch.setattr("reposcope.cli.store", lambda: store)
    result = CliRunner().invoke(app, ["migrate-reports", "--apply"])
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["documents_updated"] >= 2
    assert Path(payload["backup"]).exists()
    assert store.job(jid)["report"]["schema_version"] == REPORT_SCHEMA_VERSION
