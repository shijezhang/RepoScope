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


def test_question_relevant_implementation_precedes_imports_and_documentation(store, git_repo):
    before = 'import os\n\n\ndef describe():\n    """A description."""\n    return 0\n\n\ndef compute_price(value):\n    return value\n'
    after = (
        before.replace("import os", "import sys")
        .replace("A description.", "More description.")
        .replace("return value", "return value + 1")
    )
    report = changed_report(store, git_repo, {"module.py": before}, {"module.py": after})
    report["question"] = "Explain the compute_price change"
    pairs = list(change_windows(store, report))
    assert pairs[0]["owners"] == ["compute_price"]
    assert "return value + 1" in pairs[0]["head"]["source"]
    assert len(pairs) == 3


def test_change_artifacts_are_cached_but_still_bound_to_the_run(store, git_repo, monkeypatch):
    import copy

    import pytest

    from reposcope.agent.change_evidence import cached_changes
    from reposcope.agent.state import AgentJournal
    from reposcope.config import RepoScopeError

    report = changed_report(store, git_repo, {"a.py": "X = 1\n"}, {"a.py": "X = 2\n"})
    journal = AgentJournal(store)
    entries = cached_changes(journal, report)
    original = store.snapshot
    calls = []

    def read(sid):
        calls.append(sid)
        return original(sid)

    monkeypatch.setattr(store, "snapshot", read)
    assert cached_changes(journal, report) is entries
    assert calls == []
    other = copy.deepcopy(report)
    other["run_id"] = "other"
    other_entries = cached_changes(journal, other)
    assert len(calls) == 2
    assert other_entries[0][1] != entries[0][1]
    with pytest.raises(RepoScopeError, match="Unknown artifact"):
        journal.read_artifact("other", entries[0][1])
    recovered = journal.read_artifact("other", other_entries[0][1])["change_window"]
    assert validate_evidence(store, report, recovered["head"]["evidence_id"])["source"] == "X = 2"


def test_window_includes_nearby_consumer_guard_not_just_changed_value(store, git_repo):
    before = 'def render(value):\n    text = str(value)\n\n    # formatting\n    # nearby consumer\n\n    if text:\n        return f"[default: {text}]"\n    return ""\n'
    after = before.replace("text = str(value)", 'text = "quoted" if value == "" else str(value)')
    report = changed_report(store, git_repo, {"render.py": before}, {"render.py": after})
    (pair,) = list(change_windows(store, report))
    for side in ("base", "head"):
        assert "if text:" in pair[side]["source"]
        assert 'return f"[default: {text}]"' in pair[side]["source"]
        validate_evidence(store, report, pair[side]["evidence_id"])


def test_overlapping_windows_share_one_body_but_keep_exact_change_ranges(store, git_repo):
    before = "def compute(x):\n    first = x\n    middle = 0\n    last = x\n    return first + middle + last\n"
    after = before.replace("first = x", "first = x + 1").replace("last = x", "last = x + 2")
    report = changed_report(store, git_repo, {"a.py": before}, {"a.py": after})
    assert len(report["changes"][0]["hunks"]) == 2
    (pair,) = list(change_windows(store, report))
    assert pair["hunk_indices"] == [0, 1]
    assert pair["hunk_ranges"] == report["changes"][0]["hunks"]
    assert "middle = 0" in pair["head"]["source"]  # Context, not a newly changed line.
    validate_evidence(store, report, pair["base"]["evidence_id"])
    validate_evidence(store, report, pair["head"]["evidence_id"])


def test_coalescing_does_not_join_different_owners_or_unbounded_chains(store, git_repo):
    from reposcope.agent.change_evidence import grouped_hunks

    change = {"old_path": "a.py", "path": "a.py"}
    rows = [
        (
            (0, 0, 0, 0, "a.py", i),
            change,
            i,
            {"old_start": 1 + i * 10, "old_count": 1, "new_start": 1 + i * 10, "new_count": 1},
            ["f"],
        )
        for i in range(20)
    ]
    groups = grouped_hunks(rows)
    assert len(groups) > 1
    assert sum(len(g["indices"]) for g in groups) == 20
    assert all(
        max(h["old_start"] for h in g["hunks"]) - min(h["old_start"] for h in g["hunks"]) + 13 <= 80 for g in groups
    )
    rows[1] = (*rows[1][:4], ["other"])
    assert any(g["owners"] == ["other"] and g["indices"] == [1] for g in grouped_hunks(rows))
