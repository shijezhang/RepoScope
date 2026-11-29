"""Build a source-grounded, explicitly unreviewed Agent task/review packet."""

import argparse
import json
import re
import subprocess
from pathlib import Path

from benchmarks.runners.case_locator import locate_case
from reposcope.models import digest

ROOT = Path(__file__).resolve().parents[2]


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True)


def historical_candidates(repo_name, limit=9):
    repository = ROOT / "artifacts/repositories" / repo_name
    rows = git(
        repository, "log", "--no-merges", "--format=%H%x09%P%x09%s", "--regexp-ignore-case", "--grep=fix", "-150"
    ).splitlines()
    excluded = {"ffd43e9dc3b90bd698088fc7ebac9dbc6a4444b2", "89599a9541af14bcf906fc4ed58ccbdf403802ba"}
    candidates, groups = [], set()
    for row in rows:
        head, parents, subject = row.split("\t", 2)
        if head in excluded or not parents:
            continue
        if re.search(r"typo|mypy|ruff|flake8|extlinks|lint", subject, re.I):
            continue
        base = parents.split()[0]
        paths = git(repository, "diff", "--name-only", base, head).splitlines()
        python_paths = [path for path in paths if path.endswith(".py") and not path.startswith(("tests/", "docs/"))]
        if not python_paths or len(python_paths) > 4:
            continue
        patch = git(repository, "diff", "--no-ext-diff", base, head, "--", *python_paths)
        if len(patch.encode()) > 16000:
            continue
        pr = re.findall(r"#(\d+)", subject)
        group = f"{repo_name}:PR{pr[-1]}" if pr else f"{repo_name}:commit:{head}"
        if group in groups or group in {"click:PR2733", "httpx:PR3442"}:
            continue
        groups.add(group)
        candidates.append(
            {
                "task_id": f"{repo_name}-agent-history-{len(candidates) + 1:02d}",
                "repo_id": repo_name,
                "repository": str(repository.relative_to(ROOT)),
                "base_sha": base,
                "head_sha": head,
                "origin_group": group,
                "group_review_status": "needs_human_confirmation",
                "split": "development",
                "annotation_status": "unreviewed",
                "source_kind": "real-upstream-history",
                "source_url": f"https://github.com/{'pallets/click' if repo_name == 'click' else 'encode/httpx'}/commit/{head}",
                "subject": subject,
                "changed_paths": paths,
                "patch_hash": digest(patch),
                "question": f"Investigate the Python change described as: {subject}. Explain affected behavior with source evidence, and distinguish unverified hypotheses from actual test observations.",
                "allowed_inputs": [
                    "task question derived from public commit subject",
                    "base/head snapshots",
                    "registered tool outputs",
                ],
                "forbidden_inputs": ["human reference answer", "gold evidence IDs", "head failure labels"],
                "success_contract": [
                    "Answer the task with relevant snapshot-bound evidence",
                    "Preserve material unknowns",
                    "Never claim unexecuted or incomparable tests passed",
                ],
                "acceptable_outcomes": ["supported_answer", "partial", "inconclusive"],
            }
        )
        if len(candidates) == limit:
            break
    return candidates


def build(output):
    existing = json.loads((ROOT / "benchmarks/agent/development-tasks.json").read_text())[:12]
    for task in existing:
        case = locate_case(task["source_case_id"])
        task.update(
            base_sha=case["base"],
            head_sha=case["head"],
            repository=case["replay_repository"],
            group_review_status="needs_human_confirmation",
        )
        repo_name = task["source_case_id"].split("-")[0]
        task["origin_group"] = repo_name + ":controlled-development-family"
    cases = existing + historical_candidates("click") + historical_candidates("httpx")
    output.mkdir(parents=True, exist_ok=True)
    tasks_path = output / "tasks.json"
    if tasks_path.exists():
        raise ValueError("Review packets are immutable; choose a new output directory")
    tasks_path.write_text(json.dumps(cases, ensure_ascii=False, indent=2) + "\n")
    annotations = [
        {
            "task_id": task["task_id"],
            "origin_group": task["origin_group"],
            "split": task["split"],
            "annotation_status": "unreviewed",
            "reviewer_kind": None,
            "reviewer_id": None,
            "reviewed_at": None,
            "reference_answer": None,
            "required_evidence": [],
            "acceptable_unknowns": [],
            "critical_errors": [],
            "requires_validation": None,
            "group_review_status": "needs_human_confirmation",
            "adjudication": None,
        }
        for task in cases
    ]
    (output / "annotations.template.json").write_text(json.dumps(annotations, ensure_ascii=False, indent=2) + "\n")
    manifest = {
        "task_count": len(cases),
        "task_hash": digest(cases),
        "formal_scoring_allowed": False,
        "annotation_status": "unreviewed",
        "schema_version": 1,
        "reason": "Independent human semantic and origin-group review is required",
        "historical_sources": sum(task.get("source_kind") == "real-upstream-history" for task in cases),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (output / "README.md").write_text(
        "# Agent 开发集复核包\n\n这是待人工复核材料，不是金标或正式效果评测。\n\n"
        "请逐题核对固定 SHA 的代码、任务问题、最小必要证据、允许保留的未知、关键错误与是否必须执行测试。"
        "同源变更的分组还需人工确认。填写 reviewer_kind=human、reviewer_id、reviewed_at 和裁决后，"
        "由评分入口验证元数据；机器只校验字段，不能证明填写者真的完成了复核。\n\n"
        "历史已分析的两个 holdout candidates 不作为本轮未见测试集。新 holdout 需在开发方案冻结后另行建立并复核。\n"
    )
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.output), indent=2))
