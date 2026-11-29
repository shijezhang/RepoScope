"""Run manifest identity, implementation hash and validation scope binding."""

import hashlib
from pathlib import Path

from reposcope.agent.contracts import PROMPT_VERSION, SCHEMA_VERSION
from reposcope.execution.profile import profile_binding
from reposcope.models import digest


def implementation_hash():
    root = Path(__file__).resolve().parents[1]
    return digest(
        {
            str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob("*.py"))
        }
    )


def validation_scope(store, report, budget):
    repo = store.get("repositories", report["repo_id"])
    profile_id = repo.get("profile_id")
    # Authorization binds profile identity; the executor validates it before execution.
    profile = profile_binding(store.settings, repo) if profile_id else None
    binding = {
        "run_id": report["run_id"],
        "repo_id": report["repo_id"],
        "base": report["base"],
        "head": report["head"],
        "plan_id": report["test_plan"]["plan_id"],
        "profile_id": profile_id,
        "profile_hash": digest(profile),
        "budget": budget,
        "test_seconds": store.settings.test_seconds,
        "attempt": 1,
        "test_assets": "Frozen base/head repository trees; runner records collection and selected asset hashes",
    }
    return {**binding, "scope_hash": digest(binding)}


def build_manifest(provider, report, retrieval, scope, budget, features):
    return {
        "base": report["base"],
        "head": report["head"],
        "parser": report["metadata"].get("parser"),
        "retrieval": retrieval,
        "model": provider.model,
        "destination": getattr(provider, "base_url", "test"),
        "tool_mode": getattr(provider, "mode", "json"),
        "request_options": getattr(provider, "request_options", {}),
        "tokenizer": getattr(getattr(provider, "token_budget", None), "binding", {}),
        "implementation_hash": implementation_hash(),
        "schema_version": SCHEMA_VERSION,
        "prompt_version": PROMPT_VERSION,
        "budget": budget,
        "features": features,
        "validation_scope": scope,
    }
