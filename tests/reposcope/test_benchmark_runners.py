"""Benchmark runners are evidence tools; they must stay importable and use canonical product modules."""

import ast
import os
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
    stems = {path.stem for path in RUNNERS.glob("*.py")}
    assert MODULE_LEVEL_SCRIPTS <= stems
    assert stems - MODULE_LEVEL_SCRIPTS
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
            env={**os.environ, "PYTHONPATH": str(ROOT)},
        )
        if result.returncode:
            failures.append(f"{module}: {result.stderr.strip().splitlines()[-1:]}")
    assert not failures, "Benchmark runner import failures:\n" + "\n".join(failures)


def imported_targets(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if base:
                yield base, node.lineno
            for alias in node.names:
                target = (base + "." + alias.name).strip(".")
                if target:
                    yield target, node.lineno
        elif isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, node.lineno
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if (
                node.func.attr in {"import_module", "__import__"}
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                yield node.args[0].value, node.lineno


def test_benchmark_runners_do_not_import_moved_modules():
    violations = []
    for path in sorted(RUNNERS.glob("*.py")):
        for target, line in imported_targets(ast.parse(path.read_text(), filename=str(path))):
            if target in FORBIDDEN_MODULES or target.startswith(tuple(name + "." for name in FORBIDDEN_MODULES)):
                violations.append(f"{path.relative_to(ROOT)}:{line}: {target}")
    assert not violations, "Benchmark runners import moved modules:\n" + "\n".join(violations)


def test_moved_module_guard_catches_aliases_and_dynamic_imports():
    tree = ast.parse(
        "from reposcope.agent import recovery\n"
        "import importlib\n"
        "importlib.import_module('reposcope.indexing.publication')\n"
    )
    targets = {target for target, _ in imported_targets(tree)}
    assert "reposcope.agent.recovery" in targets
    assert "reposcope.indexing.publication" in targets
