import ast
from collections.abc import Iterator
from graphlib import CycleError, TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FEATURES = PROJECT_ROOT / "features"


def _parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))


def _imports(tree: ast.Module, path: Path) -> Iterator[tuple[str, int]]:
    package = ".".join(path.relative_to(PROJECT_ROOT).parent.parts)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, node.lineno
        elif isinstance(node, ast.ImportFrom):
            base = resolve_name("." * node.level + (node.module or ""), package)
            yield base, node.lineno
            for alias in node.names:
                yield f"{base}.{alias.name}", node.lineno


def test_panels_and_console_use_feature_apis() -> None:
    violations: set[str] = set()
    entry_points = [
        *FEATURES.rglob("panel.py"),
        *FEATURES.rglob("views.py"),
        *(PROJECT_ROOT / "hubs").rglob("panel.py"),
        PROJECT_ROOT / "admin" / "console.py",
    ]
    for path in entry_points:
        tree = _parse(path)
        relative = path.relative_to(PROJECT_ROOT)
        for imported, line in _imports(tree, path):
            parts = imported.split(".")
            if parts[0] == "hubs" and path.is_relative_to(FEATURES):
                violations.add(f"{relative}:{line}: Pass navigation callbacks from the hub instead of importing it.")
            if parts[0] in {"features", "hubs"} and "cog" in parts:
                violations.add(f"{relative}:{line}: Import a shared view or feature service instead of the cog.")
            if parts[0] == "features" and "repository" in parts:
                violations.add(f"{relative}:{line}: Use the feature service or store API instead of its repository.")
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr == "get_cog":
                violations.add(f"{relative}:{node.lineno}: Use a service or callback instead of get_cog.")

    assert not violations, "\n".join(sorted(violations))


def test_feature_module_imports_are_acyclic() -> None:
    for feature in sorted(path for path in FEATURES.iterdir() if path.is_dir()):
        paths = {
            ".".join(path.relative_to(PROJECT_ROOT).with_suffix("").parts).removesuffix(".__init__"): path
            for path in sorted(feature.rglob("*.py"))
        }
        dependencies = {
            module: {name for name, _ in _imports(_parse(path), path) if name in paths and name != module}
            for module, path in paths.items()
        }
        try:
            TopologicalSorter(dependencies).prepare()
        except CycleError as error:
            cycle = " -> ".join(error.args[1])
            raise AssertionError(
                f"{cycle}: Move the shared view or logic into a module both sides can import."
            ) from None
