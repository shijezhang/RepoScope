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
    legacy = {key: value for key, value in report.items() if key != "schema_version"}
    normalized = normalize(legacy)
    assert normalized["schema_version"] == REPORT_SCHEMA_VERSION
    assert normalized["future_extension"] == {"kept": True}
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
