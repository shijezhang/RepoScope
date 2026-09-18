"""Evidence-gap planning; models may revise hypotheses but not deterministic impact sets."""

from reposcope.agent.contracts import EvidenceGap, Hypothesis, InvestigationPlan


def initial_plan(report):
    hypotheses = []
    changes = report.get("changes", [])
    if report.get("impacts"):
        for side in ("base", "head"):
            items = [item for item in report["impacts"] if item["side"] == side]
            if items:
                hypotheses.append(
                    Hypothesis(
                        hypothesis_id="impact-" + side,
                        statement=f"The {side} snapshot contains structurally affected symbols; behavior remains unverified",
                        evidence_ids=[item["evidence_id"] for item in items[:3]],
                        gaps=[
                            EvidenceGap(question="Which paths explain the user's specific question?", kind="graph"),
                            EvidenceGap(
                                question="Is there counterevidence or an unresolved dynamic path?",
                                kind="counterexample",
                            ),
                        ],
                    )
                )
    else:
        hypotheses.append(
            Hypothesis(
                hypothesis_id="change-scope",
                statement="No structural impacts were found; this alone does not prove no behavioral change",
                gaps=[EvidenceGap(question="Is this a no-op or a change outside the parser's supported scope?")],
            )
        )
    if any(
        word in report.get("question", "").lower()
        for word in ("test", "regression", "behavior", "验证", "回归", "行为")
    ):
        hypotheses.append(
            Hypothesis(
                hypothesis_id="behavior",
                statement="Existing tests may or may not detect a behavioral change",
                gaps=[EvidenceGap(question="Can comparable registered tests resolve the question?", kind="behavior")],
            )
        )
    return InvestigationPlan(
        goal=report.get("question") or "Investigate the supplied change and preserve uncertainty",
        hypotheses=hypotheses[:5],
        next_action=(
            "Check the registered plan and, when authorized, use run_tests to collect and compare tests; "
            "collection_required is not an unavailable environment"
        )
        if any(h.hypothesis_id == "behavior" for h in hypotheses)
        else "Locate relevant evidence before choosing a validation or final answer",
        stop_condition=f"Address the question for {len(changes)} changed files, or explain remaining evidence gaps",
    ).model_dump()


def assess_observation(plan, result):
    """Attach observation IDs without upgrading the semantic status of hypotheses."""
    data = result.get("data")
    feedback = {
        "tool": result["tool"],
        "status": result["status"],
        "new_evidence_ids": result.get("evidence_ids", []),
        "error_code": result.get("error_code"),
        "error_message": result.get("error_message"),
    }
    if result["tool"] == "get_test_candidates" and isinstance(data, dict):
        feedback.update(
            plan_status=data.get("status"),
            collection_required=data.get("collection_required"),
            plan_id=data.get("plan_id"),
            selected_count=data.get("nodeids_total", 0),
        )
        if data.get("collection_required"):
            feedback["recommended_action"] = "run_tests"
            feedback["reason"] = "Only run_tests performs collection and validation for the current plan."
            plan["next_action"] = (
                "Use run_tests with the current plan_id if authorized; rereading candidates does not collect tests"
            )
    if result["tool"] in {"search_code", "find_symbol"}:
        hits = data.get("hits", []) if isinstance(data, dict) else data if isinstance(data, list) else []
        feedback.update(
            hit_count=len(hits),
            hits=[
                {
                    "path": hit["symbol"]["path"],
                    "qualname": hit["symbol"]["qualname"],
                    "evidence_id": hit["evidence_id"],
                }
                for hit in hits[:3]
            ],
        )
    if result["tool"] in {"get_neighbors", "find_paths"} and isinstance(data, dict):
        edges = data.get("relations", [])
        paths = data.get("paths", [])
        feedback.update(
            relations=edges[:3],
            relations_omitted=max(0, len(edges) - 3),
            paths=paths[:1],
            paths_omitted=max(0, len(paths) - 1),
            unresolved_total=data.get("unresolved_total", 0),
            source_evidence=data.get("source_evidence", [])[:5],
            artifact_id=result.get("artifact_id"),
            truncated=data.get("truncated", False),
        )
    if result["tool"] in {"run_tests", "get_test_result"} and isinstance(data, dict):
        feedback.update(test_status=data.get("status"), comparable=data.get("comparable", False))
        feedback.update(
            total_test_results=data.get("total_test_results"),
            findings=data.get("findings", [])[:5],
            findings_truncated=data.get("findings_truncated", False) or len(data.get("findings", [])) > 5,
        )
        if not data.get("comparable", False):
            feedback["constraint"] = "Unavailable/non-comparable execution is not evidence of a behavioral regression"
        plan["next_action"] = (
            "Use returned test feedback now; do not reread get_test_result. Cite execution_refs for observations."
        )
    return {"plan": plan, "feedback": feedback}
