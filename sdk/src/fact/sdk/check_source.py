"""
The static half of `fact.sdk.check`: a workflow file's imports and calls, read from its syntax tree before it runs.

A workflow imports only `fact.sdk` of fact (its `__all__`), never `temporalio`, `fact.core` or a `fact.sdk.<module>`,
and never calls `execute_activity`: steps run activities, workflows never do.
"""

import ast
from dataclasses import dataclass
from pathlib import Path

import fact.sdk

WORKFLOWS = "workflows"
ALLOWED_MODULE = "fact.sdk"  # the one module of fact a project workflow imports
FORBIDDEN_ROOTS = ("temporalio", "fact")  # of these, only `fact.sdk` itself
FORBIDDEN_CALLS = frozenset({"execute_activity", "start_activity", "execute_local_activity", "start_local_activity"})


@dataclass(frozen=True)
class Problem:
    """One thing wrong, in `where` (a file relative to the project root, or a workflow)."""

    where: str
    message: str

    def __str__(self) -> str:
        """Render it as `where: message`."""
        return f"{self.where}: {self.message}"


def workflow_files(fact_dir: Path) -> list[Path]:
    """Return the workflow files the worker loads: `.fact/workflows/*.py`, sorted, `_`-prefixed ones skipped."""
    return [p for p in sorted((fact_dir / WORKFLOWS).glob("*.py")) if not p.name.startswith("_")]


def where_in(fact_dir: Path, path: Path) -> str:
    try:
        return path.relative_to(fact_dir.parent).as_posix()
    except ValueError:
        return str(path)


def _imported(node: ast.Import | ast.ImportFrom) -> list[str]:
    """Return the modules an import statement imports (`from fact import sdk` imports `fact.sdk`)."""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if node.level or not node.module:
        return []  # relative: the project's own modules
    if node.module in FORBIDDEN_ROOTS:
        return [f"{node.module}.{alias.name}" for alias in node.names]
    return [node.module]


def _forbidden(module: str) -> bool:
    root = module.partition(".")[0]
    return root in FORBIDDEN_ROOTS and module != ALLOWED_MODULE


def _not_public(node: ast.Import | ast.ImportFrom) -> list[str]:
    """Return the names a `from fact.sdk import ...` takes that `fact.sdk` does not export (its internals)."""
    if not isinstance(node, ast.ImportFrom) or node.level or node.module != ALLOWED_MODULE:
        return []
    return [alias.name for alias in node.names if alias.name not in fact.sdk.__all__]


def _called(node: ast.Call) -> str | None:
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    return func.id if isinstance(func, ast.Name) else None


def source_problems(source: str, where: str) -> list[Problem]:
    """Check one workflow file's imports and calls from its syntax tree; a file that does not parse is a problem."""
    try:
        tree = ast.parse(source, filename=where)
    except SyntaxError as exc:
        return [Problem(where, f"does not parse: {exc.msg} (line {exc.lineno})")]
    problems: list[Problem] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            problems += [
                Problem(where, f"line {node.lineno}: imports {m}; a workflow imports only {ALLOWED_MODULE} of fact")
                for m in _imported(node)
                if _forbidden(m)
            ]
            problems += [
                Problem(where, f"line {node.lineno}: imports {name} from {ALLOWED_MODULE}, which does not export it")
                for name in _not_public(node)
            ]
        elif isinstance(node, ast.Call) and (name := _called(node)) in FORBIDDEN_CALLS:
            problems.append(
                Problem(where, f"line {node.lineno}: calls {name}; steps run activities, workflows never do")
            )
    return problems


def static_problems(fact_dir: Path) -> list[Problem]:
    """Check every workflow file's imports and calls, without running anything."""
    problems: list[Problem] = []
    for path in workflow_files(fact_dir):
        problems += source_problems(path.read_text(encoding="utf-8"), where_in(fact_dir, path))
    return problems
