"""
The static half of `fact.sdk.check`: a workflow or hook file's imports and calls, read from its syntax tree before it runs.

A workflow (`.fact/workflows/*.py`) or a project hook (`.fact/hooks/*.py`) imports only `fact.sdk` of fact (its
`__all__`) and the project's own `.fact` modules (relative imports), never `temporalio`, `fact.core` or a
`fact.sdk.<module>`, and never calls `execute_activity`: steps run activities, workflows and hooks never do.
"""

import ast
import traceback
from dataclasses import dataclass
from pathlib import Path

import fact.sdk

WORKFLOWS = "workflows"
HOOKS_DIR = "hooks"
SCORERS = "scorers"
ALLOWED_MODULE = "fact.sdk"  # the one module of fact a project workflow imports
FORBIDDEN_ROOTS = ("temporalio", "fact")  # of these, only `fact.sdk` itself
FORBIDDEN_CALLS = frozenset({"execute_activity", "start_activity", "execute_local_activity", "start_local_activity"})


@dataclass(frozen=True)
class Problem:
    """One thing wrong, in `where` (a file relative to the project root, or a workflow), at `line` when known."""

    where: str
    message: str
    line: int | None = None  # 1-based, best effort: a syntax error, an import error's frame, a YAML or field error

    def __str__(self) -> str:
        """Render it as `where: message`."""
        return f"{self.where}: {self.message}"


def workflow_files(fact_dir: Path) -> list[Path]:
    """Return the workflow files the worker loads: `.fact/workflows/*.py`, sorted, `_`-prefixed ones skipped."""
    return [p for p in sorted((fact_dir / WORKFLOWS).glob("*.py")) if not p.name.startswith("_")]


def scorer_files(fact_dir: Path) -> list[Path]:
    """Return the scorer files the worker loads: `.fact/scorers/*.py`, sorted, `_`-prefixed ones skipped."""
    return [p for p in sorted((fact_dir / SCORERS).glob("*.py")) if not p.name.startswith("_")]


def hook_files(fact_dir: Path) -> list[Path]:
    """Return the project hook files the worker loads: `.fact/hooks/*.py`, sorted, `_`-prefixed ones skipped."""
    return [p for p in sorted((fact_dir / HOOKS_DIR).glob("*.py")) if not p.name.startswith("_")]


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


def source_problems(source: str, where: str, what: str = "a workflow") -> list[Problem]:
    """Check one workflow (or hook, `what`) file's imports and calls from its syntax tree; one that does not parse is a problem."""
    try:
        tree = ast.parse(source, filename=where)
    except SyntaxError as exc:
        return [Problem(where, f"does not parse: {exc.msg} (line {exc.lineno})", exc.lineno)]
    problems: list[Problem] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            problems += [
                Problem(
                    where,
                    f"line {node.lineno}: imports {m}; {what} imports only {ALLOWED_MODULE} of fact",
                    node.lineno,
                )
                for m in _imported(node)
                if _forbidden(m)
            ]
            problems += [
                Problem(
                    where,
                    f"line {node.lineno}: imports {name} from {ALLOWED_MODULE}, which does not export it",
                    node.lineno,
                )
                for name in _not_public(node)
            ]
        elif isinstance(node, ast.Call) and (name := _called(node)) in FORBIDDEN_CALLS:
            problems.append(
                Problem(
                    where,
                    f"line {node.lineno}: calls {name}; steps run activities, workflows and hooks never do",
                    node.lineno,
                )
            )
    return problems


def import_problem(fact_dir: Path, path: Path, exc: BaseException) -> Problem:
    """
    Return the problem of a workflow file that does not import, at the line that raised it when known.

    A syntax error names its own file and line; any other error its traceback's last frame inside `.fact/` (in a
    helper module the workflow imports, that file is the problem's `where`).
    """
    where, message = where_in(fact_dir, path), f"does not import: {type(exc).__name__}: {exc}"
    if isinstance(exc, SyntaxError) and exc.filename and exc.lineno:
        return _at(fact_dir, path, Path(exc.filename), exc.lineno, message)
    frames = [f for f in traceback.extract_tb(exc.__traceback__) if _inside(fact_dir, Path(f.filename))]
    if frames and frames[-1].lineno:
        return _at(fact_dir, path, Path(frames[-1].filename), frames[-1].lineno, message)
    return Problem(where, message)


def _inside(fact_dir: Path, file: Path) -> bool:
    return file.resolve().is_relative_to(fact_dir.resolve())


def _at(fact_dir: Path, path: Path, file: Path, line: int, message: str) -> Problem:
    if not _inside(fact_dir, file):
        return Problem(where_in(fact_dir, path), message)
    if file.resolve() == path.resolve():
        return Problem(where_in(fact_dir, path), message, line)
    return Problem(where_in(fact_dir, file.resolve()), f"{message} (importing {where_in(fact_dir, path)})", line)


def static_problems(fact_dir: Path) -> list[Problem]:
    """Check every workflow and hook file's imports and calls, without running anything."""
    problems: list[Problem] = []
    for path in workflow_files(fact_dir):
        problems += source_problems(path.read_text(encoding="utf-8"), where_in(fact_dir, path))
    for path in scorer_files(fact_dir):
        problems += source_problems(path.read_text(encoding="utf-8"), where_in(fact_dir, path), "a scorer")
    for path in hook_files(fact_dir):
        problems += source_problems(path.read_text(encoding="utf-8"), where_in(fact_dir, path), "a hook")
    return problems
