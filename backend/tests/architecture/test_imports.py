"""Import rules (architecture §5.2, ADR-27; Technical Design §5.4).

Rules apply to every module that exists under app/. Packages that later
milestones create are checked automatically once they appear.
"""

import ast
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

APP_DIR = Path(__file__).resolve().parents[2] / "app"

DOMAIN_PACKAGES = (
    "app.interpreter", "app.evidence", "app.router", "app.analyzers", "app.recovery",
    "app.compliance", "app.workspace", "app.dossier", "app.traces", "app.engines",
)
FORBIDDEN_IN_DOMAIN = ("app.orchestrator", "app.adapters", "app.llm", "app.api", "fastapi", "sqlite3")
# Engines are pure: no clock reads, randomness, I/O, or network (FR-CLK-09, FR-TTC-01, NFR-02, architecture §5.2 rule 6).
IMPURE_STDLIB = (
    "datetime", "time", "random", "secrets", "uuid", "os", "io", "pathlib", "shutil", "tempfile",
    "socket", "ssl", "http", "urllib", "subprocess", "threading", "multiprocessing", "asyncio", "logging", "sqlite3",
)
ORCHESTRATOR_ONLY = ("app.orchestrator.persistence", "app.adapters", "app.llm")
API_LAYER = ("app.main", "app.api")


def _within(module: str, package: str) -> bool:
    return module == package or module.startswith(package + ".")


def _is_stdlib(module: str) -> bool:
    return module.split(".")[0] in sys.stdlib_module_names


def _own_engine(module: str, target: str) -> bool:
    """An engine package's modules may import each other (e.g. app.engines.ttce.*), but not another engine."""
    parts = module.split(".")
    return len(parts) >= 3 and _within(target, ".".join(parts[:3]))


def _module_name(path: Path, app_dir: Path) -> str:
    parts = ("app",) + path.relative_to(app_dir).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _imports(path: Path, module: str) -> Iterator[str]:
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                parts = package.split(".")
                base = ".".join(parts[: len(parts) - (node.level - 1)])
                target = f"{base}.{node.module}" if node.module else base
            else:
                target = node.module or ""
            yield target
            # `from pkg import name` may import a submodule.
            yield from (f"{target}.{alias.name}" for alias in node.names if alias.name != "*")


def scan(app_dir: Path) -> dict[str, set[str]]:
    """Map each module under app_dir to the modules it imports."""
    return {
        _module_name(path, app_dir): set(_imports(path, _module_name(path, app_dir)))
        for path in sorted(app_dir.rglob("*.py"))
    }


def violations(graph: dict[str, set[str]]) -> list[str]:
    found = []
    for module, imported in sorted(graph.items()):
        for target in sorted(imported):
            if _within(module, "app.models") and not (
                _is_stdlib(target) or _within(target, "pydantic") or _within(target, "app.models")
            ):
                found.append(f"{module} -> {target}: models import only the standard library, pydantic, and models")
            if _within(module, "app.engines") and not (
                _is_stdlib(target) or _within(target, "app.models") or _own_engine(module, target)
            ):
                found.append(f"{module} -> {target}: engines import only models and the standard library")
            if _within(module, "app.engines") and any(_within(target, m) for m in IMPURE_STDLIB):
                found.append(f"{module} -> {target}: engines must not read clocks, use randomness, or do I/O")
            if any(_within(module, p) for p in DOMAIN_PACKAGES) and any(_within(target, f) for f in FORBIDDEN_IN_DOMAIN):
                found.append(f"{module} -> {target}: domain packages must not import infrastructure")
            if any(_within(module, p) for p in API_LAYER) and any(_within(target, d) for d in DOMAIN_PACKAGES):
                found.append(f"{module} -> {target}: the API layer calls the orchestrator, never engines or domain components")
            for restricted in ORCHESTRATOR_ONLY:
                if (
                    _within(target, restricted)
                    and not _within(module, "app.orchestrator")
                    and not _within(module, restricted)
                ):
                    found.append(f"{module} -> {target}: only the orchestrator imports {restricted}")
    return found


def test_scan_covers_m1_modules() -> None:
    graph = scan(APP_DIR)
    assert {"app.config", "app.main", "app.engines.stockout.clock", "app.models.common", "app.models.provenance",
            "app.models.versions", "app.models.errors"} <= set(graph)
    assert "app.models.common" in graph["app.models.provenance"]


def test_scan_covers_ttce_modules() -> None:
    graph = scan(APP_DIR)
    assert {f"app.engines.ttce.{name}" for name in ("rules", "inputs", "timeline", "cost", "quotes", "estimate")} <= set(graph)


def test_scan_covers_recovery_modules() -> None:
    graph = scan(APP_DIR)
    assert {f"app.recovery.{name}" for name in ("inputs", "candidates", "evaluate", "ranking", "planner")} <= set(graph)
    # The Planner calls the Stock-out Clock as a pure library (contracts §6.2).
    assert "app.engines.stockout.clock" in graph["app.recovery.evaluate"]


@pytest.mark.parametrize(
    ("package", "allowed"),
    [
        # Architecture §16.2: interpreter, evidence, and router depend on models; the router also on the analyzers.
        ("app.interpreter", ("app.models", "app.interpreter", "pydantic")),
        ("app.evidence", ("app.models", "app.evidence", "pydantic")),
        ("app.router", ("app.models", "app.router", "app.analyzers")),
        # Analyzers may compose engines and the Planner (architecture §5.2 rule 3), never other components.
        ("app.analyzers", ("app.models", "app.analyzers", "app.engines", "app.recovery")),
    ],
)
def test_m6_packages_depend_only_on_what_the_architecture_allows(package: str, allowed: tuple[str, ...]) -> None:
    graph = scan(APP_DIR)
    modules = {m for m in graph if _within(m, package)}
    assert len(modules) > 1, package
    for module in modules:
        for target in graph[module]:
            assert _is_stdlib(target) or any(_within(target, a) for a in allowed), (module, target)


def test_m6_packages_read_no_files() -> None:
    # Keyword tables and evidence come in as parsed data; the orchestrator does the I/O.
    graph = scan(APP_DIR)
    for module, imported in graph.items():
        if any(_within(module, p) for p in ("app.interpreter", "app.evidence", "app.router", "app.analyzers")):
            assert not any(_within(t, m) for t in imported for m in ("pathlib", "io", "os", "json", "open")), module


def test_compliance_imports_only_models_and_the_standard_library() -> None:
    # Architecture §16.2: compliance depends on models only; it never reads engines, the Planner, or files.
    graph = scan(APP_DIR)
    modules = {m for m in graph if _within(m, "app.compliance")}
    assert {f"app.compliance.{name}" for name in ("inputs", "gdp_rules", "framework")} <= modules
    for module in modules:
        for target in graph[module]:
            assert _is_stdlib(target) or _within(target, "app.models") or _within(target, "app.compliance"), (module, target)
            assert not any(_within(target, m) for m in ("pathlib", "io", "os", "json")), (module, target)


def test_import_rules_hold() -> None:
    assert violations(scan(APP_DIR)) == []


def test_models_do_not_import_config() -> None:
    graph = scan(APP_DIR)
    for module, imported in graph.items():
        if _within(module, "app.models"):
            assert not any(_within(t, "app.config") for t in imported), module


def test_checker_detects_violations(tmp_path: Path) -> None:
    app_dir = tmp_path / "app"
    files = {
        "__init__.py": "",
        "models/__init__.py": "",
        "models/bad.py": "import app.config\nimport requests\n",
        "engines/__init__.py": "",
        "engines/ttce/__init__.py": "",
        "engines/ttce/timeline.py": "from ...models import common\nimport fastapi\n",
        "engines/ttce/cost.py": "from app.engines.ttce.timeline import x\nfrom .rules import y\n",
        "engines/ttce/estimate.py": "from app.engines.stockout import clock\n",
        "engines/stockout/__init__.py": "",
        "engines/stockout/clock.py": "from dataclasses import dataclass\nfrom datetime import date\nimport random\n",
        "recovery/__init__.py": "",
        "recovery/rank.py": "from app.orchestrator import service\nimport sqlite3\n",
        "auth/__init__.py": "",
        "auth/users.py": "from app.llm.client import LlmClient\n",
        "orchestrator/__init__.py": "",
        "orchestrator/service.py": "from app.adapters.simulated import SimulatedDataAdapter\nfrom .persistence import db\n",
        "adapters/__init__.py": "",
        "adapters/simulated.py": "from .base import DataAdapter\n",
        "main.py": "from app.engines.ttce import timeline\nfrom app.orchestrator import service\n",
    }
    for name, source in files.items():
        (app_dir / name).parent.mkdir(parents=True, exist_ok=True)
        (app_dir / name).write_text(source)

    found = violations(scan(app_dir))

    def hits(prefix: str) -> list[str]:
        return [v for v in found if v.startswith(prefix)]

    assert any("app.config" in v for v in hits("app.models.bad"))
    assert any("requests" in v for v in hits("app.models.bad"))
    clock_hits = hits("app.engines.stockout.clock")
    assert any(" -> datetime:" in v for v in clock_hits) and any(" -> random:" in v for v in clock_hits)
    assert not any(" -> dataclasses:" in v for v in clock_hits)
    # The relative import of models is allowed; only fastapi is flagged.
    assert hits("app.engines.ttce.timeline")
    assert all(" -> fastapi:" in v for v in hits("app.engines.ttce.timeline"))
    # An engine's own modules may import each other; another engine may not be imported.
    assert hits("app.engines.ttce.cost") == []
    assert any("app.engines.stockout" in v for v in hits("app.engines.ttce.estimate"))
    assert any("app.orchestrator" in v for v in hits("app.recovery.rank"))
    assert any("sqlite3" in v for v in hits("app.recovery.rank"))
    assert any("app.llm" in v for v in hits("app.auth.users"))
    assert [v for v in hits("app.main") if "app.engines" in v] and not [v for v in hits("app.main") if "app.orchestrator" in v]
    assert hits("app.orchestrator.service") == []
    assert hits("app.adapters.simulated") == []


@pytest.mark.parametrize(
    ("package", "expected"),
    [("app.dossier", {"app.dossier.canonical", "app.dossier.validator"}), ("app.traces", {"app.traces.builder", "app.traces.closure"})],
)
def test_dossier_and_traces_are_pure_and_import_only_models(package: str, expected: set[str]) -> None:
    # Pure (contracts §10.2); each depends only on models (architecture §16.2), not on the other.
    graph = scan(APP_DIR)
    modules = {m for m in graph if _within(m, package)}
    assert expected <= modules
    for module in modules:
        for target in graph[module]:
            assert (_is_stdlib(target) and not any(_within(target, m) for m in IMPURE_STDLIB)) or _within(
                target, "app.models"
            ) or _within(target, "pydantic") or _within(target, package), (module, target)
