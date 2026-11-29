"""Benchmark runners are evidence tools; they must stay importable and use canonical product modules."""

import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNNERS = ROOT / "benchmarks" / "runners"
FORBIDDEN_MODULES = {
    "reposcope.agent.recovery",
    "reposcope.indexing.publication",
}
# Archived protocol replay script whose required CLI arguments and work run at module import.
MODULE_LEVEL_SCRIPTS = {"agent_delivery_audit"}


def test_benchmark_runners_import_in_clean_processes():
    assert {path.stem for path in RUNNERS.glob("*.py")} - MODULE_LEVEL_SCRIPTS
    failures = []
    for path in sorted(RUNNERS.glob("*.py")):
        if path.stem in MODULE_LEVEL_SCRIPTS:
            continue
        module = f"benchmarks.runners.{path.stem}"
        result = subprocess.run(
            [sys.executable, "-c", f"import {module}"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=60,
            env={"PYTHONPATH": str(ROOT)},
        )
        if result.returncode:
            failures.append(f"{module}: {result.stderr.strip().splitlines()[-1:]}")
    assert not failures, "Benchmark runner import failures:\n" + "\n".join(failures)


def test_benchmark_runners_do_not_import_moved_modules():
    violations = []
    for path in sorted(RUNNERS.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
            targets = []
            if isinstance(node, ast.ImportFrom) and node.module:
                targets.append(node.module)
            elif isinstance(node, ast.Import):
                targets.extend(alias.name for alias in node.names)
            for target in targets:
                if target in FORBIDDEN_MODULES:
                    violations.append(f"{path.relative_to(ROOT)}:{node.lineno}: {target}")
    assert not violations, "Benchmark runners import moved modules:\n" + "\n".join(violations)
