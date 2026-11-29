import subprocess

import pytest

from reposcope.analysis.impact import analyze
from reposcope.config import Settings
from reposcope.graph.store import Store
from reposcope.indexing.parser import build_snapshot


@pytest.fixture
def store(tmp_path):
    return Store(Settings(home=tmp_path / "state", allowed_roots=(tmp_path,)))


@pytest.fixture
def git_repo(tmp_path):
    path = tmp_path / "repo with spaces"
    path.mkdir()

    def git(*args):
        return subprocess.check_output(["git", "-C", str(path), *args], stderr=subprocess.DEVNULL).decode().strip()

    git("init", "-b", "main")
    git("config", "user.name", "RepoScope fixture")
    git("config", "user.email", "fixture@example.invalid")

    def commit(files, message="fixture"):
        for name, content in files.items():
            target = path / name
            if content is None:
                target.unlink()
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content)
        git("add", "-A")
        git("commit", "-m", message)
        return git("rev-parse", "HEAD")

    return {"repo_id": "fixture", "name": "fixture", "path": str(path)}, commit, git


@pytest.fixture
def investigation(store, git_repo):
    # Most tests isolate execution/recovery. Default model planning is exercised separately.
    store.settings.agent_features = {"planning": False}
    repo, commit, _ = git_repo
    base_sha = commit(
        {
            "calc.py": "def total(x):\n    return x\n",
            "api.py": "from calc import total\ndef order(x):\n    return total(x)\n",
        }
    )
    head_sha = commit({"calc.py": "def total(x):\n    return x + 1\n"})
    store.put("repositories", repo["repo_id"], repo)
    base, head = (build_snapshot(store, repo, sha) for sha in (base_sha, head_sha))
    run_id = store.enqueue(
        "analysis",
        {"repo_id": repo["repo_id"], "base": base_sha, "head": head_sha, "agent": True, "agent_backend": "durable"},
    )
    report = analyze(store, repo, base, head, run_id, question="Investigate the change to total")
    store.update(run_id, "analyzing", result=report)
    return report
