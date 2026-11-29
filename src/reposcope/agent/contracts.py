"""Versioned investigation contracts. Model assertions never create execution facts."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from reposcope.models import Claim
from reposcope.versions import INVESTIGATION_PROMPT_VERSION, INVESTIGATION_SCHEMA_VERSION

SCHEMA_VERSION = INVESTIGATION_SCHEMA_VERSION
PROMPT_VERSION = INVESTIGATION_PROMPT_VERSION


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EvidenceGap(StrictModel):
    question: str = Field(min_length=1, max_length=500)
    kind: Literal["source", "graph", "behavior", "environment", "counterexample"] = "source"
    resolved: bool = False


class ExecutionReference(StrictModel):
    execution_id: str = Field(min_length=1, max_length=200)
    kind: Literal["collection", "comparison"] = "comparison"


class Hypothesis(StrictModel):
    hypothesis_id: str = Field(min_length=1, max_length=80)
    statement: str = Field(min_length=1, max_length=600)
    status: Literal["open", "supported", "contradicted", "unknown"] = "open"
    evidence_ids: list[str] = Field(default_factory=list, max_length=12)
    counterevidence_ids: list[str] = Field(default_factory=list, max_length=12)
    execution_refs: list[ExecutionReference] = Field(default_factory=list, max_length=3)
    gaps: list[EvidenceGap] = Field(default_factory=list, max_length=5)


class InvestigationPlan(StrictModel):
    goal: str = Field(min_length=1, max_length=4000)
    hypotheses: list[Hypothesis] = Field(default_factory=list, min_length=1, max_length=5, validate_default=True)
    next_action: str = Field(default="Investigate the highest priority evidence gap", max_length=500)
    stop_condition: str = Field(default="Answer with evidence or preserve unresolved gaps", max_length=500)
    ready_to_answer: bool = False


class QueryReference(StrictModel):
    artifact_id: str = Field(min_length=64, max_length=64)


class RelationReference(QueryReference):
    edge_index: int = Field(ge=0, le=49)


class InvestigationClaim(Claim):
    model_config = ConfigDict(extra="forbid")
    claim_id: str = Field(min_length=1, max_length=100)
    text: str = Field(min_length=1, max_length=1500)
    status: Literal["inferred", "unknown"] = "inferred"
    evidence_ids: list[str] = Field(default_factory=list, max_length=20)
    counterevidence_ids: list[str] = Field(default_factory=list, max_length=20)
    kind: Literal["structural", "behavioral", "unresolved", "relation", "query"] = "structural"
    relation_refs: list[RelationReference] = Field(default_factory=list, max_length=3)
    query_refs: list[QueryReference] = Field(default_factory=list, max_length=3)
    limitations: list[str] = Field(default_factory=list, max_length=10)
    execution_refs: list[ExecutionReference] = Field(default_factory=list, max_length=3)


class AgentAnswer(StrictModel):
    summary: str = Field(min_length=1, max_length=3000)
    claims: list[InvestigationClaim] = Field(default_factory=list, max_length=8)
    execution_refs: list[ExecutionReference] = Field(default_factory=list, max_length=3)
    unknowns: list[str] = Field(default_factory=list, max_length=15)
    next_steps: list[str] = Field(default_factory=list, max_length=8)
    completeness: Literal["complete", "partial", "inconclusive"] = "partial"


class ToolResult(StrictModel):
    call_id: str
    tool: str
    status: Literal["ok", "error", "cached"]
    data: Any = None
    evidence_ids: list[str] = Field(default_factory=list)
    truncated: bool = False
    payload_offloaded: bool = False
    artifact_id: str | None = None
    error_code: str | None = None
    error_message: str | None = Field(default=None, max_length=500)
    retryable: bool = False
    seconds: float = 0
    replayed_unknown_attempts: int = Field(default=0, ge=0, le=1)


class AgentBudget(StrictModel):
    tokens: int = Field(default=12000, ge=2000, le=100000)
    decisions: int = Field(default=6, ge=1, le=20)
    tools: int = Field(default=12, ge=1, le=40)
    active_seconds: float = Field(default=60, ge=1, le=600)
    tool_seconds: float = Field(default=30, ge=1, le=120)
    output_tokens: int = Field(default=1200, ge=128, le=4096)
    validations: Literal[1] = 1


class AgentFeatures(StrictModel):
    planning: bool = True
    graph_expansion: bool = True
    adaptive_queries: bool = True
    context_packing: bool = True
    single_shot: bool = False
    compact_references: bool = True
    semantic_review: bool = False


class ResumeInput(StrictModel):
    version: int = Field(ge=1)
    action: Literal["approve", "deny", "continue"]
    scope_hash: str | None = None


class FollowupInput(StrictModel):
    question: str = Field(min_length=1, max_length=4000)
    head: str | None = Field(default=None, max_length=200)
    allow_tests: bool = False
