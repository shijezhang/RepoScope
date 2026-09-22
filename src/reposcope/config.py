import json
import os
from dataclasses import dataclass, field
from pathlib import Path


def agent_budget_settings():
    source = os.getenv("REPOSCOPE_AGENT_BUDGET_CONFIG")
    if not source:
        return {}
    try:
        path = Path(source).expanduser()
        if path.stat().st_size > 65536:
            raise ValueError("Budget configuration exceeds 64 KB")
        value = json.loads(path.read_text())
        if not isinstance(value, dict):
            raise ValueError("Expected a budget object")
        return value
    except (OSError, ValueError) as exc:
        raise RepoScopeError("agent_configuration_error", "Cannot read server Agent budget configuration") from exc


@dataclass
class Settings:
    home: Path = field(default_factory=lambda: Path(os.getenv("REPOSCOPE_HOME", "artifacts/state")).resolve())
    allowed_roots: tuple[Path, ...] = field(
        default_factory=lambda: tuple(
            Path(p).resolve() for p in os.getenv("REPOSCOPE_ALLOWED_ROOTS", str(Path.cwd())).split(os.pathsep)
        )
    )
    max_files: int = 15000
    max_file_bytes: int = 1_000_000
    max_total_bytes: int = 80_000_000
    max_nodes: int = 1500
    max_depth: int = 8
    job_seconds: int = 180
    test_seconds: int = 120
    lease_seconds: int = 30
    agent_retrieval_profile: str = field(
        default_factory=lambda: os.getenv("REPOSCOPE_AGENT_RETRIEVAL_PROFILE", "basic")
    )
    agent_budget: dict = field(default_factory=agent_budget_settings)
    agent_features: dict = field(
        default_factory=lambda: {"semantic_review": os.getenv("REPOSCOPE_AGENT_SEMANTIC_REVIEW", "0") == "1"}
    )


class RepoScopeError(Exception):
    def __init__(self, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.code, self.message, self.retryable = code, message, retryable
