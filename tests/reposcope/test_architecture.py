"""Executable architecture constraints; see docs/decisions/017-architecture-boundaries.md."""

import ast
import json
import tomllib
from pathlib import Path

import reposcope

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "reposcope"

CORE = {"config", "evidence", "lifecycle", "limitations", "models", "report_schema", "versions"}
PACKAGES = {
    "agent",
    "analysis",
    "api",
    "coverage",
    "execution",
    "graph",
    "indexing",
    "jobs",
    "llm",
    "reports",
    "repository",
    "retrieval",
} | CORE

# Each package may import only itself, lower layers and the listed dependencies.
ALLOWED = {
    "config": CORE,
    "versions": CORE,
    "lifecycle": CORE,
    "models": CORE,
    "evidence": CORE,
    "limitations": CORE,
    "report_schema": CORE,
    "repository": CORE | {"repository"},
    "coverage": CORE | {"coverage"},
    "graph": CORE | {"graph"},
    "execution": CORE | {"coverage", "execution", "repository"},
    "indexing": CORE | {"indexing", "repository"},
    "retrieval": CORE | {"indexing", "retrieval"},
    "llm": CORE | {"llm"},
    "analysis": CORE | {"analysis", "coverage", "repository"},
    "agent": CORE | {"agent", "execution", "graph", "llm", "retrieval"},
    "reports": CORE | {"agent", "analysis", "reports"},
    "jobs": CORE | {"agent", "analysis", "coverage", "execution", "indexing", "jobs", "reports", "repository"},
    "api": CORE | {"agent", "api", "graph", "jobs", "llm", "reports", "repository"},
    "cli": PACKAGES | {"cli"},
}

PERSISTENCE_OWNERS = {
    "graph/store.py",
    "agent/state.py",
    "execution/runner.py",
    "retrieval/embedding_cache.py",
}
VERSION_LITERALS = (
    "ast312-resolver-v5",
    "investigation-v2",
    "investigation-v17-method-context",
    "analysis-report-v1",
)
TERMINAL_STATES = {"completed", "failed", "cancelled", "interrupted"}


def package_of(path):
    relative = path.relative_to(SRC)
    return relative.parts[0] if len(relative.parts) > 1 else path.stem


def imported_targets(path):
    """Yield (full module, line) for every reposcope dependency, resolving relative imports."""
    relative = path.relative_to(SRC)
    tree = ast.parse(path.read_text(), filename=str(path))
    for node in ast.walk(tree):
        targets = []
        if isinstance(node, ast.ImportFrom):
            if node.level:
                base = list(relative.with_suffix("").parts[:-1])
                base = base[: len(base) - node.level + 1]
                resolved = ".".join(base + ([node.module] if node.module else []))
                targets.append("reposcope." + resolved if resolved else "reposcope")
            elif node.module:
                targets.append(node.module)
        elif isinstance(node, ast.Import):
            targets.extend(alias.name for alias in node.names)
        for target in targets:
            if target == "reposcope" or target.startswith("reposcope."):
                yield target, node.lineno


def imported_packages(path):
    for target, line in imported_targets(path):
        if target == "reposcope":
            yield "reposcope", line
        else:
            yield target.split(".")[1], line


def package_graph():
    graph = {name: set() for name in PACKAGES | {"cli"}}
    for path in SRC.rglob("*.py"):
        current = package_of(path)
        graph.setdefault(current, set())
        for dependency, _ in imported_packages(path):
            if dependency not in {"reposcope", current}:
                graph[current].add(dependency)
    return graph


def module_graph():
    modules = {}
    for path in SRC.rglob("*.py"):
        relative = path.relative_to(SRC)
        name = ".".join(relative.with_suffix("").parts)
        if name.endswith(".__init__"):
            name = name[: -len(".__init__")]
        modules[name] = path
    graph = {name: set() for name in modules}
    for name, path in modules.items():
        for target, _ in imported_targets(path):
            if target == "reposcope":
                continue
            parts = target.removeprefix("reposcope.").split(".")
            for size in range(len(parts), 0, -1):
                candidate = ".".join(parts[:size])
                if candidate in modules:
                    if candidate != name:
                        graph[name].add(candidate)
                    break
    return graph


def find_cycle(graph):
    state = {}

    def visit(node, trail):
        state[node] = 1
        for neighbor in sorted(graph.get(node, ())):
            if state.get(neighbor) == 1:
                return trail + [neighbor]
            if state.get(neighbor, 0) == 0:
                found = visit(neighbor, trail + [neighbor])
                if found:
                    return found
        state[node] = 2
        return None

    for node in sorted(graph):
        if state.get(node, 0) == 0:
            found = visit(node, [node])
            if found:
                return found
    return None


def test_every_package_is_explicit():
    assert (SRC / "__init__.py").exists()
    missing = [
        str(directory.relative_to(SRC))
        for directory in SRC.rglob("*")
        if directory.is_dir() and directory.name != "__pycache__" and not (directory / "__init__.py").exists()
    ]
    assert not missing, f"Packages without __init__.py: {missing}"


def test_no_package_dependency_cycle():
    cycle = find_cycle(package_graph())
    assert cycle is None, "Package dependency cycle: " + " -> ".join(cycle or [])


def test_no_module_dependency_cycle():
    cycle = find_cycle(module_graph())
    assert cycle is None, "Module dependency cycle: " + " -> ".join(cycle or [])


def test_package_dependencies_follow_declared_layers():
    violations = []
    for path in SRC.rglob("*.py"):
        current = package_of(path)
        for dependency, line in imported_packages(path):
            if dependency == "reposcope":
                continue
            if dependency not in ALLOWED[current]:
                violations.append(f"{path.relative_to(SRC)}:{line}: {current} -> {dependency}")
    assert not violations, "Layering violations:\n" + "\n".join(violations)


def test_reports_agent_dependency_is_narrow():
    allowed = {"reposcope.agent.contracts", "reposcope.agent.verifier"}
    violations = []
    for path in (SRC / "reports").rglob("*.py"):
        for target, line in imported_targets(path):
            if target.startswith("reposcope.agent") and target not in allowed:
                violations.append(f"{path.relative_to(SRC)}:{line}: {target}")
    assert not violations, "Reports may only import agent contracts/verifier:\n" + "\n".join(violations)


def test_schema_access_is_owned_by_persistence_modules():
    violations = []
    for path in SRC.rglob("*.py"):
        relative = str(path.relative_to(SRC))
        if relative in PERSISTENCE_OWNERS:
            continue
        for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if node.func.attr == "connect" and "store" in ast.unparse(node.func.value):
                violations.append(f"{relative}:{node.lineno}: direct store.connect")
            if node.func.attr == "execute" and ast.unparse(node.func.value) == "db":
                violations.append(f"{relative}:{node.lineno}: direct db.execute")
    assert not violations, "Persistence ownership violations:\n" + "\n".join(violations)


def test_version_literals_have_one_source():
    violations = []
    for path in SRC.rglob("*.py"):
        if path.name == "versions.py":
            continue
        text = path.read_text()
        violations.extend(f"{path.relative_to(SRC)}: {literal}" for literal in VERSION_LITERALS if literal in text)
    assert not violations, "Version literals outside versions.py:\n" + "\n".join(violations)


def test_report_limitations_have_one_source():
    from reposcope import limitations

    texts = [
        value
        for name, value in vars(limitations).items()
        if name.isupper() and isinstance(value, str) and len(value) > 20
    ]
    violations = []
    for path in SRC.rglob("*.py"):
        if path.name == "limitations.py":
            continue
        text = path.read_text()
        violations.extend(f"{path.relative_to(SRC)}: {value}" for value in texts if value in text)
    assert not violations, "Limitation literals outside limitations.py:\n" + "\n".join(violations)


def test_terminal_job_states_have_one_source():
    violations = []
    for path in SRC.rglob("*.py"):
        if path.name == "lifecycle.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
            if isinstance(node, (ast.Set, ast.List, ast.Tuple)):
                values = [item.value for item in node.elts if isinstance(item, ast.Constant)]
                if len(values) == len(TERMINAL_STATES) and set(values) == TERMINAL_STATES:
                    violations.append(f"{path.relative_to(SRC)}:{node.lineno}")
    assert not violations, "Terminal job states outside lifecycle.py:\n" + "\n".join(violations)


def test_release_version_is_consistent():
    package = json.loads((ROOT / "apps" / "web" / "package.json").read_text())
    lock = json.loads((ROOT / "apps" / "web" / "package-lock.json").read_text())
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert package["version"] == reposcope.__version__
    assert lock["version"] == reposcope.__version__
    assert lock["packages"][""]["version"] == reposcope.__version__
    assert project["project"]["version"] == reposcope.__version__
