"""Real offline strong-index binding, pointer movement, and cancellation probe."""

import json
import os
import time
import uuid
from pathlib import Path

from benchmarks.runners.case_locator import locate_case
from reposcope.agent.retrieval import FrozenRetrieval, freeze_retrieval
from reposcope.agent.tools import Lookup
from reposcope.analysis.impact import analyze
from reposcope.config import RepoScopeError, Settings
from reposcope.graph.store import Store
from reposcope.indexing.parser import build_snapshot
from reposcope.retrieval.publication import publish_index

ROOT = Path(__file__).resolve().parents[2]


def main():
    os.environ.update(
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_HUB_DISABLE_IMPLICIT_TOKEN="1",
        TOKENIZERS_PARALLELISM="false",
        OMP_NUM_THREADS="4",
    )
    root = ROOT / "artifacts/agent-upgrade" / ("retrieval-" + uuid.uuid4().hex)
    store = Store(Settings(home=root / "state"))
    case = locate_case("fixture-01")
    repo = {"repo_id": "fixture-01", "path": str(ROOT / case["replay_repository"])}
    store.put("repositories", repo["repo_id"], repo)
    base, head = (build_snapshot(store, repo, case[side]) for side in ("base", "head"))
    report = analyze(store, repo, base, head, "retrieval-probe", question="Compute a non-negative total amount")
    models = json.loads((ROOT / "benchmarks/manifests/models.json").read_text())
    for field in ("embedding", "reranker"):
        models[field] = str(ROOT / models[field])
    models["cache_dir"] = str(root / "vectors")
    profile = root / "state/retrieval-profiles/agent-strong.json"
    profile.parent.mkdir(exist_ok=True)
    profile.write_text(json.dumps({"mode": "strong", "models": models, "publication_profile": "agent-strong"}))
    started = time.monotonic()
    publications = [publish_index(store, snap, "agent-strong", models) for snap in (base, head)]
    binding = freeze_retrieval(store, report, "agent-strong")
    # Move the mutable pointer back to base; a head query must remain head-bound.
    moved = publish_index(store, base, "agent-strong", models)
    engine = FrozenRetrieval(store, report, binding)
    result = engine.query(
        "search_code",
        Lookup(snapshot_id=head.snapshot_id, query="compute a non-negative amount", limit=3),
        deadline=time.monotonic() + 90,
    )
    exact = engine.query("find_symbol", Lookup(snapshot_id=head.snapshot_id, query="total", limit=3))
    cancelled = None
    try:
        engine.query(
            "search_code",
            Lookup(snapshot_id=head.snapshot_id, query="calculate invoice", limit=3),
            deadline=time.monotonic() + 0.01,
        )
    except RepoScopeError as exc:
        cancelled = exc.code
    document = {
        "scope": "Real local model engineering probe; no relevance labels or quality claims",
        "publications": publications,
        "binding": binding,
        "moved_pointer": moved,
        "head_query": result,
        "exact_query": exact,
        "deadline_result": cancelled,
        "seconds": time.monotonic() - started,
    }
    checks = {
        "both_published": all(row["activated"] for row in publications),
        "head_binding_preserved": result["retrieval"]["snapshot_id"] == head.snapshot_id
        and result["retrieval"]["publication_id"] == publications[1].get("publication_id"),
        "strong_used": result["retrieval"]["mode"] == "strong",
        "identifier_preferred": exact["retrieval"]["mode"] == "identifier",
        "deadline_enforced": cancelled == "tool_timeout",
    }
    document["checks"] = checks
    (root / "result.json").write_text(json.dumps(document, indent=2) + "\n")
    print(
        json.dumps({"output": str(root / "result.json"), "checks": checks, "seconds": document["seconds"]}), flush=True
    )
    if not all(checks.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
