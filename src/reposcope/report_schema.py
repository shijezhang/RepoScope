"""Authoritative analysis-report schema.

Reports are persisted as JSON dicts and exchanged with the API unchanged. This
model is the single definition of their structure: construction validates the
document, and ``normalize`` migrates a legacy dict by filling defaults and
stamping the report schema version without removing extension fields.

Execution records, agent answers and tool-call payloads stay opaque here: their
owners are the execution and agent layers. This schema owns the analysis
envelope, selection facts and citations, not those layer-owned subdocuments.
"""

from pydantic import BaseModel, ConfigDict, Field

from reposcope.models import Claim, Symbol
from reposcope.versions import REPORT_SCHEMA_VERSION


class ReportSide(BaseModel):
    model_config = ConfigDict(extra="allow")
    snapshot_id: str
    commit_sha: str


class ReportChange(BaseModel):
    model_config = ConfigDict(extra="allow")
    path: str
    old_path: str
    status: str
    hunks: list[dict] = Field(default_factory=list)


class ReportImpact(BaseModel):
    model_config = ConfigDict(extra="allow")
    symbol: Symbol
    distance: int = Field(ge=0)
    path: list[dict] = Field(default_factory=list)
    change_type: str = "potential_caller"
    resolution: str = "resolved"
    evidence_id: str
    side: str


class ReportSymbolMapping(BaseModel):
    model_config = ConfigDict(extra="allow")
    base_id: str
    head_id: str
    method: str
    exact_content: bool


class ReportTestPlan(BaseModel):
    model_config = ConfigDict(extra="allow")
    plan_id: str
    status: str
    nodeids: list[str] = Field(default_factory=list)
    strategy: str | None = None
    reasons: list[str] = Field(default_factory=list)
    snapshot_id: str | None = None
    uncovered: list[str] = Field(default_factory=list)
    estimated_seconds: float | None = None
    coverage_source_snapshot: str | None = None
    coverage_evidence_ids: list[str] | None = None
    coverage_use: str | None = None
    collection_required: bool | None = None
    nodeids_total: int | None = None
    nodeids_truncated: bool | None = None


class AnalysisReport(BaseModel):
    model_config = ConfigDict(extra="allow")
    schema_version: str = REPORT_SCHEMA_VERSION
    run_id: str
    revision: int = Field(ge=1)
    repo_id: str
    mode: str = "direct"
    question: str = ""
    base: ReportSide
    head: ReportSide
    changes: list[ReportChange] = Field(default_factory=list)
    patch_hash: str
    symbol_mappings: list[ReportSymbolMapping] = Field(default_factory=list)
    impacts: list[ReportImpact] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    test_plan: ReportTestPlan
    executions: list[dict] = Field(default_factory=list)
    completeness: str = "partial"
    tool_calls: list[dict] = Field(default_factory=list)
    metadata: dict = Field(default_factory=dict)
    agent_answer: dict | None = None
    status: str | None = None


def normalize(report):
    """Validate a report document and migrate defaults without dropping extensions."""
    return AnalysisReport.model_validate(report).model_dump(mode="json", exclude_none=True)
