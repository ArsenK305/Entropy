"""Keep the backend entry point and application package free of import cycles."""

from __future__ import annotations

import ast
import importlib.util
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _project_modules() -> dict[str, Path]:
    """Map in-project Python module names to source files."""
    sources = [PROJECT_ROOT / "app.py"]
    sources.extend((PROJECT_ROOT / "entropy_app").rglob("*.py"))
    modules: dict[str, Path] = {}
    for source in sources:
        relative = source.relative_to(PROJECT_ROOT).with_suffix("")
        parts = relative.parts
        module_name = (
            ".".join(parts[:-1]) if parts[-1] == "__init__" else ".".join(parts)
        )
        modules[module_name] = source
    return modules


def _module_dependencies(module_name: str, source: Path, known_modules: set[str]) -> set[str]:
    """Extract imports that resolve to project modules, including relative imports."""
    tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
    dependencies: set[str] = set()
    current_package = (
        module_name
        if source.name == "__init__.py"
        else module_name.rpartition(".")[0]
    )

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in known_modules:
                    dependencies.add(alias.name)
            continue
        if not isinstance(node, ast.ImportFrom):
            continue

        if node.level:
            relative_name = "." * node.level + (node.module or "")
            try:
                imported_module = importlib.util.resolve_name(
                    relative_name, current_package
                )
            except ImportError:
                continue
        else:
            imported_module = node.module or ""

        if imported_module in known_modules:
            dependencies.add(imported_module)
        for alias in node.names:
            child_module = f"{imported_module}.{alias.name}" if imported_module else ""
            if child_module in known_modules:
                dependencies.add(child_module)

    return dependencies


def _find_cycles(graph: dict[str, set[str]]) -> list[tuple[str, ...]]:
    """Return deterministic import-cycle paths from a directed module graph."""
    state: dict[str, int] = {}
    stack: list[str] = []
    cycles: list[tuple[str, ...]] = []

    def visit(module: str) -> None:
        state[module] = 1
        stack.append(module)
        for dependency in sorted(graph.get(module, set())):
            if state.get(dependency, 0) == 0:
                visit(dependency)
            elif state[dependency] == 1:
                cycle_start = stack.index(dependency)
                cycles.append(tuple(stack[cycle_start:] + [dependency]))
        stack.pop()
        state[module] = 2

    for module in sorted(graph):
        if state.get(module, 0) == 0:
            visit(module)
    return cycles


class BackendModuleArchitectureTests(unittest.TestCase):
    def _dependency_graph(self) -> dict[str, set[str]]:
        modules = _project_modules()
        module_names = set(modules)
        return {
            name: _module_dependencies(name, source, module_names)
            for name, source in modules.items()
        }

    def test_entry_point_and_application_modules_have_no_import_cycles(self) -> None:
        cycles = _find_cycles(self._dependency_graph())

        self.assertEqual(
            cycles,
            [],
            "Backend import cycle(s): "
            + "; ".join(" -> ".join(cycle) for cycle in cycles),
        )

    def test_only_entry_point_composes_http_adapters(self) -> None:
        graph = self._dependency_graph()
        http_adapters = {
            name
            for name in graph
            if name.startswith("entropy_app.") and name.endswith("_http")
        }
        violations = [
            f"{module} -> {dependency}"
            for module, dependencies in graph.items()
            if module != "app"
            for dependency in sorted(dependencies & (http_adapters | {"app"}))
        ]

        self.assertEqual(
            violations,
            [],
            "Only app.py should compose HTTP adapters; package modules must not "
            "depend on the application entry point or sibling HTTP adapters.",
        )

    def test_storage_adapters_have_explicit_composition_boundaries(self) -> None:
        graph = self._dependency_graph()
        expected_consumers = {
            "entropy_app.career_store": {"entropy_app.store"},
            "entropy_app.chat_turn_store": {"entropy_app.store"},
            "entropy_app.conversation_store": {"entropy_app.store"},
            # Order creation writes its Argus event in the same transaction.
            "entropy_app.observability_store": {
                "entropy_app.order_store",
                "entropy_app.store",
            },
            "entropy_app.order_store": {"entropy_app.store"},
            "entropy_app.task_store": {"entropy_app.store"},
        }
        actual_consumers = {
            adapter: {
                module
                for module, dependencies in graph.items()
                if adapter in dependencies
            }
            for adapter in expected_consumers
        }

        self.assertEqual(
            actual_consumers,
            expected_consumers,
            "Storage adapters should be composed behind Store; OrderStore may "
            "depend on the shared Argus event writer to preserve transactionality.",
        )

    def test_chat_request_validation_stays_independent_of_jobs_and_storage(self) -> None:
        dependencies = self._dependency_graph()["entropy_app.chat_request"]

        self.assertNotIn("entropy_app.chat_jobs", dependencies)
        self.assertNotIn("entropy_app.store", dependencies)

    def test_workspace_agent_core_is_independent_of_telegram_transport(self) -> None:
        graph = self._dependency_graph()

        self.assertNotIn(
            "entropy_app.workspace_agent_telegram",
            graph["entropy_app.workspace_agent"],
        )
        self.assertIn(
            "entropy_app.workspace_agent",
            graph["entropy_app.workspace_agent_telegram"],
        )

    def test_workspace_agent_composer_is_independent_of_workflow_and_transports(self) -> None:
        graph = self._dependency_graph()
        dependencies = graph["entropy_app.workspace_agent_composer"]

        self.assertIn("entropy_app.workspace_agent_errors", dependencies)
        for module in (
            "entropy_app.workspace_agent",
            "entropy_app.workspace_agent_cli",
            "entropy_app.workspace_agent_telegram",
        ):
            self.assertNotIn(module, dependencies)

    def test_workspace_agent_transports_share_runtime_without_transport_coupling(self) -> None:
        graph = self._dependency_graph()
        runtime_dependencies = graph["entropy_app.workspace_agent_runtime"]

        self.assertIn("entropy_app.workspace_agent_composer", runtime_dependencies)
        self.assertIn("entropy_app.workspace_agent_errors", runtime_dependencies)

        for adapter in (
            "entropy_app.workspace_agent_telegram",
            "entropy_app.workspace_agent_cli",
        ):
            self.assertIn("entropy_app.workspace_agent_runtime", graph[adapter])
        self.assertNotIn(
            "entropy_app.workspace_agent_telegram",
            graph["entropy_app.workspace_agent_runtime"],
        )
        self.assertNotIn(
            "entropy_app.workspace_agent_cli",
            graph["entropy_app.workspace_agent_runtime"],
        )

    def test_cycle_detector_reports_the_dependency_path(self) -> None:
        graph = {
            "alpha": {"beta"},
            "beta": {"gamma"},
            "gamma": {"alpha"},
        }

        self.assertEqual(_find_cycles(graph), [("alpha", "beta", "gamma", "alpha")])


if __name__ == "__main__":
    unittest.main()
