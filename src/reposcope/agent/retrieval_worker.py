"""Killable local-model retrieval worker. Never loads LLM credentials or downloads weights."""

import json
import sys
from pathlib import Path

from reposcope.agent.retrieval import FrozenRetrieval
from reposcope.agent.tools import Lookup
from reposcope.config import RepoScopeError, Settings
from reposcope.graph.store import Store


def main():
    try:
        request_path = Path(sys.argv[1])
        if request_path.stat().st_size > 2_000_000:
            raise ValueError("Retrieval request exceeds its size bound")
        request = json.loads(request_path.read_text())
        store = Store(Settings(home=Path(request["home"])))
        engine = FrozenRetrieval(store, request["report"], request["binding"])
        result = engine.query(request["tool"], Lookup.model_validate(request["arguments"]))
        print(json.dumps({"result": result}))
    except (RepoScopeError, ValueError, KeyError, OSError) as exc:
        print(json.dumps({"error_code": getattr(exc, "code", "retrieval_worker_failed")}))


if __name__ == "__main__":
    main()
