"""Tool-specific output contracts, separate from model argument validation."""

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from reposcope.config import RepoScopeError
from reposcope.models import Relation, Symbol


class ResultModel(BaseModel):
    model_config = ConfigDict(extra="allow")


class SearchHit(ResultModel):
    symbol: Symbol
    score: float = Field(allow_inf_nan=False)
    sources: list[str]
    evidence_id: str


class SearchResult(ResultModel):
    hits: list[SearchHit]
    retrieval: dict
    truncated: bool


class NeighborResult(ResultModel):
    relations: list[Relation]
    truncated: bool


class PathResult(ResultModel):
    paths: list[list[Relation]]
    truncated: bool
    expanded: int = Field(ge=0)


class EvidenceResult(ResultModel):
    snapshot_id: str
    path: str
    start: int = Field(ge=1)
    end: int = Field(ge=1)
    source: str
    content_hash: str


class CandidateResult(ResultModel):
    plan_id: str
    status: str
    nodeids: list[str]
    nodeids_total: int = Field(ge=0)
    collection_required: bool


class ExecutionResult(ResultModel):
    status: str
    selected_count: int = Field(ge=0)
    comparable: bool
    findings: list[dict]
    findings_truncated: bool
    total_test_results: int = Field(ge=0)


RESULTS = {
    "get_neighbors": NeighborResult,
    "find_paths": PathResult,
    "read_evidence": EvidenceResult,
    "get_test_candidates": CandidateResult,
    "get_test_result": ExecutionResult,
    "run_tests": ExecutionResult,
}


def validate_tool_result(name, data):
    try:
        if name in {"search_code", "find_symbol"}:
            if isinstance(data, list):
                TypeAdapter(list[SearchHit]).validate_python(data)
            else:
                SearchResult.model_validate(data)
        else:
            RESULTS[name].model_validate(data)
    except (ValidationError, KeyError) as exc:
        raise RepoScopeError("invalid_tool_result", "Tool output failed its result schema") from exc
    return data
