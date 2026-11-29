import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from reposcope.versions import PARSER_VERSION

REPORT_SIDES = ("base", "head")


def digest(value) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def symbol_label(path: str, qualname: str) -> str:
    """Stable user-facing symbol identity used in tool results and observations."""
    return path + ":" + (qualname or "<module>")


def snapshot_scope(report) -> set[str]:
    """Snapshots that a persisted analysis report may cite."""
    return {report[side]["snapshot_id"] for side in REPORT_SIDES}


def report_sides(report, snapshot_id) -> list[str]:
    """Report sides that own a snapshot; both sides can share one snapshot."""
    return [side for side in REPORT_SIDES if report[side]["snapshot_id"] == snapshot_id]


class Symbol(BaseModel):
    model_config = ConfigDict(extra="allow")
    symbol_id: str
    snapshot_id: str
    path: str
    module: str
    qualname: str
    kind: str
    start: int
    end: int
    signature: str = ""
    content_hash: str


class Relation(BaseModel):
    source_id: str
    target_id: str
    relation_type: Literal["CONTAINS", "IMPORTS", "CALLS", "INHERITS"]
    snapshot_id: str
    line: int
    resolution: Literal["resolved", "candidate"] = "resolved"
    method: str = "ast-static"


class Snapshot(BaseModel):
    snapshot_id: str
    repo_id: str
    commit_sha: str
    tree_hash: str
    manifest_hash: str
    parser_version: str = PARSER_VERSION
    status: str = "ready"
    files: dict[str, str]
    symbols: list[Symbol]
    relations: list[Relation]
    unresolved: list[dict]
    diagnostics: list[dict]
    stats: dict = Field(default_factory=dict)

    def source_lines(self, path: str) -> list[str]:
        """Complete file lines retained by this immutable snapshot."""
        return self.files.get(path, "").splitlines()


class AnalysisInput(BaseModel):
    repo_id: str
    base: str = Field(min_length=1, max_length=200)
    head: str = Field(min_length=1, max_length=200)
    mode: Literal["direct", "pr"] = "direct"
    question: str = Field(default="", max_length=4000)
    agent: bool = False
    allow_tests: bool = False
    agent_backend: Literal["legacy", "durable", "langgraph"] = "durable"
    parent_run_id: str | None = None


class RegisterInput(BaseModel):
    path: str
    name: str | None = None
    profile_id: str | None = None


class TestRunInput(BaseModel):
    plan_id: str
    attempt: int = Field(default=1, ge=1, le=3)
    reason: str | None = Field(default=None, max_length=500)


class Claim(BaseModel):
    model_config = ConfigDict(extra="allow")
    claim_id: str
    text: str
    status: Literal["verified", "inferred", "unknown"]
    evidence_ids: list[str]
    limitations: list[str] = Field(default_factory=list)
