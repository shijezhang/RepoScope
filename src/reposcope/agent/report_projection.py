"""Project authoritative journal state into the report revision returned to jobs."""

from copy import deepcopy

from reposcope.agent.contracts import PROMPT_VERSION
from reposcope.agent.events import configured_prices, estimate_cost
from reposcope.config import RepoScopeError
from reposcope.models import digest


def project(runtime):
    report = deepcopy(runtime.report)
    report["revision"] += 1
    if runtime.state.get("answer"):
        report["agent_answer"] = runtime.state["answer"]
    report["tool_calls"] = [
        {
            "id": row["call_id"],
            "tool": row["tool"],
            "arguments": row["arguments"],
            "summary": row["summary"],
            "result": row["result"],
        }
        for row in runtime.state["history"]
    ]
    for limitation in runtime.state["retrieval"]["limitations"]:
        if limitation not in report["limitations"]:
            report["limitations"].append(limitation)
    if runtime.state["reason"] and runtime.state["reason"] != "model_finished":
        limitation = "Agent investigation incomplete: " + runtime.state["reason"]
        if limitation not in report["limitations"]:
            report["limitations"].append(limitation)
    report["metadata"]["agent"] = {
        "backend": runtime.state["backend"],
        "model": runtime.provider.model,
        "mode": getattr(runtime.provider, "mode", "json"),
        "phase": runtime.state["phase"],
        "checkpoint_version": runtime.state["version"],
        "completion_reason": runtime.state["reason"],
        "usage": runtime.usage(),
        "manifest_hash": digest(runtime.state["manifest"]),
        "manifest": runtime.state["manifest"],
        "plan": runtime.state["plan"],
        "plan_origin": runtime.state.get("plan_origin"),
        "plan_revision_count": runtime.state.get("plan_revision_count", 0),
        "assessment": runtime.state.get("assessment"),
        "semantic_review": runtime.state.get("semantic_review", {"status": "not_requested"}),
        "context_packing": runtime.state["packing"],
        "approval": runtime.state.get("approval"),
        "prompt_version": PROMPT_VERSION,
        "parent_run_id": runtime.state.get("parent_run_id"),
        "reference_handles": runtime.state.get("references", {}),
    }
    try:
        report["metadata"]["agent"]["estimated_cost"] = estimate_cost(
            runtime.usage(), runtime.provider.model, configured_prices(runtime.store)
        )
    except RepoScopeError as exc:
        report["metadata"]["agent"]["estimated_cost"] = {"amount": None, "reason": exc.code}
    runtime.journal.event(
        runtime.run_id,
        runtime.state["phase"],
        "run_yielded",
        reason=runtime.state["reason"],
        usage=runtime.usage(),
    )
    return report
