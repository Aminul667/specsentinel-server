"""The app runs with its dependencies only: hosts like Vercel don't install the dev group, so app
code must never import a dev tool when it runs (type stubs only under `if TYPE_CHECKING:`)."""

import ast
from pathlib import Path

# Modules that come only from the dev dependency group (pyproject.toml)
DEV_ONLY = ("pytest", "ruff", "pyright", "poethepoet", "watchfiles", "pypdf", "mypy_boto3")
# Developer commands, never part of the running app
DEV_SCRIPTS = Path("app/scripts")


def _is_type_checking_block(node: ast.AST) -> bool:
    if not isinstance(node, ast.If):
        return False
    test = node.test
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def _runtime_imports(tree: ast.AST) -> list[str]:
    """Modules imported outside `if TYPE_CHECKING:` blocks."""
    found: list[str] = []

    def visit(node: ast.AST) -> None:
        if _is_type_checking_block(node):
            return
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.append(node.module)
        for child in ast.iter_child_nodes(node):
            visit(child)

    visit(tree)
    return found


def test_app_code_imports_no_dev_tool_when_it_runs() -> None:
    offending = [
        f"{path}: {module}"
        for path in Path("app").rglob("*.py")
        if DEV_SCRIPTS not in path.parents
        for module in _runtime_imports(ast.parse(path.read_text(encoding="utf-8")))
        if module.split(".")[0].startswith(DEV_ONLY)
    ]
    assert offending == [], "Import these under `if TYPE_CHECKING:` (dev only): " + ", ".join(
        offending
    )
