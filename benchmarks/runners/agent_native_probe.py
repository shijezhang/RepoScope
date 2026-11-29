"""Two real native function calls with an actual scoped tool result between them."""

import json
import uuid
from pathlib import Path

from benchmarks.runners.case_locator import locate_case
from reposcope.agent.contracts import AgentAnswer
from reposcope.agent.tools import TOOLS, ToolExecutor, ToolRegistry
from reposcope.agent.verifier import validate_answer
from reposcope.analysis.impact import analyze
from reposcope.config import Settings
from reposcope.graph.store import Store
from reposcope.indexing.parser import build_snapshot
from reposcope.llm.investigation import InvestigationProvider

ROOT = Path(__file__).resolve().parents[2]


def main():
    root = ROOT / "artifacts/agent-upgrade" / ("native-" + uuid.uuid4().hex)
    store = Store(Settings(home=root / "state"))
    case = locate_case("fixture-01")
    repo = {"repo_id": "fixture-01", "path": str(ROOT / case["replay_repository"])}
    store.put("repositories", repo["repo_id"], repo)
    base, head = (build_snapshot(store, repo, case[side]) for side in ("base", "head"))
    jid = store.enqueue("analysis", {"repo_id": repo["repo_id"], "base": case["base"], "head": case["head"]})
    report = analyze(
        store, repo, base, head, jid, question="Explain total's behavior for negative and nonnegative amounts"
    )
    store.update(jid, "analyzing", result=report)
    symbol = next(symbol for symbol in head.symbols if symbol.qualname == "total")
    eid = store.evidence(head, symbol)
    provider = InvestigationProvider("native")
    evidence = {
        "scope": "Native protocol engineering check, not independently reviewed semantic quality",
        "run_id": jid,
        "base_sha": base.commit_sha,
        "head_sha": head.commit_sha,
        "provider": {"model": provider.model, "destination": provider.base_url},
        "steps": [],
    }
    try:
        context = {
            "question": "Call read_evidence once, using the target_evidence_id below. Do not request any other evidence.",
            "target_evidence_id": eid,
            "run_id": jid,
            "base": report["base"],
            "head": report["head"],
        }
        first = provider.decide_wire(
            provider.prepare(context, {"read_evidence": TOOLS["read_evidence"].model_json_schema()}, [], 600)
        )
        evidence["steps"].append(provider.last_receipt)
        if first.tool != "read_evidence" or first.arguments != {"evidence_id": eid}:
            raise ValueError("Provider did not request the one offered source item")
        registry = ToolRegistry(ToolExecutor(store, report, provider=provider))
        result = registry.invoke(first.tool, first.arguments, "internal-call-1")
        if result.status != "ok":
            raise ValueError("Source tool failed")
        history = [
            {
                "call_id": result.call_id,
                "provider_call_id": provider.last_receipt["provider_call_id"],
                "tool": first.tool,
                "arguments": first.arguments,
                "summary": first.summary,
                "result": result.model_dump(),
            }
        ]
        final = provider.decide_wire(
            provider.prepare(
                {
                    "question": report["question"],
                    "base": report["base"],
                    "head": report["head"],
                    "limitations": report["limitations"],
                },
                {"finish": AgentAnswer.model_json_schema()},
                history,
                1200,
            )
        )
        evidence["steps"].append(provider.last_receipt)
        if final.tool != "finish":
            raise ValueError("Provider did not finish")
        evidence["answer"] = validate_answer(store, report, final.arguments)
        evidence["status"] = "completed"
    except Exception as exc:
        evidence.update(status="failed", error_type=type(exc).__name__, error_code=getattr(exc, "code", None))
    evidence["usage"] = provider.usage
    (root / "result.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
    print(
        json.dumps(
            {
                "output": str(root / "result.json"),
                "status": evidence["status"],
                "usage": provider.usage,
                "error_code": evidence.get("error_code"),
            }
        ),
        flush=True,
    )
    if evidence["status"] != "completed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
