from reposcope.agent.change_evidence import change_windows
from reposcope.agent.verifier import validate_evidence
from reposcope.analysis.impact import analyze
from reposcope.indexing.parser import build_snapshot


def changed_report(store, git_repo, before, after):
    repo, commit, _ = git_repo
    old = commit(before)
    new = commit(after)
    base, head = (build_snapshot(store, repo, sha) for sha in (old, new))
    return analyze(store, repo, base, head, "window-test")


def test_module_change_window_is_local_and_both_versions_are_verifiable(store, git_repo):
    padding = "\n" * 80
    report = changed_report(
        store,
        git_repo,
        {"module.py": "FLAG = False\n" + padding + "def unrelated():\n    return 1\n"},
        {"module.py": "FLAG = True\n" + padding + "def unrelated():\n    return 1\n"},
    )
    (pair,) = list(change_windows(store, report))
    assert "FLAG = False" in pair["base"]["source"]
    assert "FLAG = True" in pair["head"]["source"]
    for side in ("base", "head"):
        assert "unrelated" not in pair[side]["source"]
        assert validate_evidence(store, report, pair[side]["evidence_id"])["source"] == pair[side]["source"]


def test_added_comment_has_zero_length_base_anchor_not_invented_deletion(store, git_repo):
    report = changed_report(store, git_repo, {"module.py": "FLAG = True\n"}, {"module.py": "# clarify\nFLAG = True\n"})
    (pair,) = list(change_windows(store, report))
    assert pair["ranges"]["old_count"] == 0
    assert "FLAG = True" in pair["base"]["source"]
    assert "# clarify" in pair["head"]["source"]
    assert "excerpt" in pair["source_scope"]


def test_added_file_and_non_python_change_do_not_fabricate_source(store, git_repo):
    report = changed_report(
        store, git_repo, {"module.py": "FLAG = True\n"}, {"new.py": "NEW = 1\n", "README.md": "new docs\n"}
    )
    pairs = list(change_windows(store, report))
    new = next(p for p in pairs if p["path"] == "new.py")
    assert new["base"]["status"] == "source_unavailable"
    assert validate_evidence(store, report, new["head"]["evidence_id"])["path"] == "new.py"
    doc = next(p for p in pairs if p["path"] == "README.md")
    assert doc["base"]["status"] == "source_unavailable"
    assert validate_evidence(store, report, doc["head"]["evidence_id"])["source"] == "new docs"
