"""Prepare a new isolated public-fixture state for the real UI acceptance script."""

import argparse
import json
import uuid
from pathlib import Path

from benchmarks.runners.case_locator import locate_case
from reposcope.config import Settings
from reposcope.graph.store import Store

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18487)
    parser.add_argument("--root", type=Path, help="New isolated output directory; never overwrite a previous UI run")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Use a local test port")
    root = args.root.resolve() if args.root else ROOT / "artifacts/agent-upgrade" / ("ui-" + uuid.uuid4().hex)
    root.mkdir(parents=True, exist_ok=False)
    store = Store(Settings(home=root / "state"))
    case = locate_case("fixture-01")
    store.put(
        "repositories",
        "fixture-01",
        {
            "repo_id": "fixture-01",
            "name": "RepoScope public fixture",
            "path": str(ROOT / case["replay_repository"]),
            "profile_id": "fixture",
        },
    )
    (store.settings.home / "profiles").mkdir(exist_ok=True)
    (store.settings.home / "profiles/fixture.json").write_bytes(
        (ROOT / "artifacts/state/profiles/fixture.json").read_bytes()
    )
    (root / "setup.json").write_text(
        json.dumps({"home": str(store.settings.home), "case": case, "port": args.port}, indent=2) + "\n"
    )
    pointer = {"root": str(root), "home": str(store.settings.home)}
    (root / "pointer.json").write_text(json.dumps(pointer, indent=2) + "\n")
    if args.root is None:
        (ROOT / "artifacts/agent-upgrade/ui-current.json").write_text(json.dumps(pointer, indent=2) + "\n")
    print(json.dumps(pointer))


if __name__ == "__main__":
    main()
