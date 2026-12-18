"""
No run state in process memory (`docs/spec/workflow-sdk.md`, Workflow design principles: Survives a restart).

A run and its activities stay correct when a worker restarts and a retry lands in another process, so `fact.worker`
and `fact.sdk` keep no run state in memory: no `asyncio.Lock`, `Event` or `Semaphore` (or a container of them, such as
`defaultdict(asyncio.Lock)`) in a module, class or instance attribute, and no module-level mutable registry. State lives
in Temporal, the database, the artifact store or on disk; coordination uses heartbeats, cancellation, idempotent
activities and the external system's own locks. This test reads the code's syntax trees; an exception goes in
`ALLOWED` with why its loss on a restart changes nothing but speed.
"""

import ast
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCES = (ROOT / "worker" / "src", ROOT / "sdk" / "src")
PRIMITIVES = frozenset({"Lock", "Event", "Semaphore", "BoundedSemaphore", "Condition"})
CONTAINERS = frozenset(
    {"dict", "list", "set", "defaultdict", "OrderedDict", "deque", "WeakValueDictionary", "WeakKeyDictionary"}
)

# `<path from the repository root>::<name>`: why keeping it in memory is safe
ALLOWED: dict[str, str] = {
    "worker/src/fact/worker/process.py::_background": (
        "references to the worker process's own background tasks (the stop-file watch), so they are not garbage"
        " collected while they run; no run's state is in it"
    ),
    "worker/src/fact/worker/live_output.py::self._sending": (
        "orders one step attempt's live uploads before its final ones, and lives as long as that attempt; a restart"
        " ends the attempt and its uploads with it, and the retry uploads every output again"
    ),
    "worker/src/fact/worker/runners/sandbox_harness.py::_FAILED": (
        "the harness volumes whose fill failed in this worker, so later prepares skip a fill that would fail again;"
        " losing it costs one more try of the fill, and a run without the volume runs uvx as before"
    ),
    "worker/src/fact/worker/wake.py::self._event": (
        "ends a runner loop's sleep early (its heartbeat, its config round) once its settings changed; losing it"
        " costs only the wait to the loop's next interval, and no run's state is in it"
    ),
}


def _asyncio_names(tree: ast.Module) -> set[str]:
    """Return the local names `from asyncio import Lock` (or `as L`) binds to a primitive."""
    return {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "asyncio"
        for alias in node.names
        if alias.name in PRIMITIVES
    }


def _holds_primitive(value: ast.expr, imported: set[str]) -> bool:
    """Whether the value makes or names an asyncio primitive anywhere in it (`asyncio.Lock()`, `defaultdict(Lock)`)."""
    for node in ast.walk(value):
        if (
            isinstance(node, ast.Attribute)
            and node.attr in PRIMITIVES
            and isinstance(node.value, ast.Name)
            and node.value.id == "asyncio"
        ):
            return True
        if isinstance(node, ast.Name) and node.id in imported:
            return True
    return False


def _empty_container(value: ast.expr) -> bool:
    """Whether the value is a new, empty mutable container: `{}`, `[]`, `set()`, `defaultdict(list)`, ..."""
    if isinstance(value, ast.Dict | ast.List | ast.Set):
        return not (value.keys if isinstance(value, ast.Dict) else value.elts)
    if isinstance(value, ast.Call):
        func = value.func
        name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
        return name in CONTAINERS and (name == "defaultdict" or not value.args)
    return False


def _targets(node: ast.stmt) -> tuple[list[ast.expr], list[ast.expr]]:
    """Return the names an assignment binds, and what to read for primitives: its value and annotation."""
    if isinstance(node, ast.Assign):
        return node.targets, [node.value]
    if isinstance(node, ast.AnnAssign) and node.value is not None:
        return [node.target], [node.value, node.annotation]
    return [], []


def _name(target: ast.expr, *, attribute_scope: bool, in_method: bool) -> str | None:
    """Return the attribute a target binds: a bare name in a module or class body, `self.<name>` in a method."""
    if isinstance(target, ast.Name) and attribute_scope:
        return target.id
    if (
        in_method
        and isinstance(target, ast.Attribute)
        and isinstance(target.value, ast.Name)
        and target.value.id == "self"
    ):
        return f"self.{target.attr}"
    return None


_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _statements(node: ast.AST, *, attribute_scope: bool, in_method: bool) -> Iterator[tuple[ast.stmt, bool, bool]]:
    """
    Yield each statement under `node` with where it is.

    `attribute_scope`: directly in a module or class body; `in_method`: inside a function of a class (nested too).
    """
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.stmt):
            yield child, attribute_scope, in_method
        if isinstance(child, ast.ClassDef):
            yield from _statements(child, attribute_scope=True, in_method=False)
        elif isinstance(child, _FUNCTIONS):
            yield from _statements(child, attribute_scope=False, in_method=in_method or isinstance(node, ast.ClassDef))
        else:
            yield from _statements(child, attribute_scope=attribute_scope, in_method=in_method)


def in_process_state(source: str) -> Iterator[tuple[str, str]]:
    """Yield each name holding run state in memory, with why: `(name, reason)`."""
    tree = ast.parse(source)
    imported = _asyncio_names(tree)
    module_level = set(map(id, tree.body))
    for node, attribute_scope, in_method in _statements(tree, attribute_scope=True, in_method=False):
        targets, read = _targets(node)
        names = (_name(t, attribute_scope=attribute_scope, in_method=in_method) for t in targets)
        for name in filter(None, names):
            if any(_holds_primitive(expr, imported) for expr in read):
                yield name, "holds an asyncio Lock, Event or Semaphore"
            elif id(node) in module_level and _empty_container(read[0]):
                yield name, "is a module-level mutable registry"


def _found() -> dict[str, str]:
    found: dict[str, str] = {}
    for source_dir in SOURCES:
        for path in sorted(source_dir.rglob("*.py")):
            where = path.relative_to(ROOT).as_posix()
            for name, reason in in_process_state(path.read_text(encoding="utf-8")):
                found[f"{where}::{name}"] = reason
    return found


def test_worker_and_sdk_keep_no_run_state_in_memory() -> None:
    found = _found()
    assert {k: v for k, v in found.items() if k not in ALLOWED} == {}
    assert sorted(set(ALLOWED) - set(found)) == []  # an entry the code no longer needs goes


def test_a_lock_dict_attribute_and_a_module_registry_are_flagged() -> None:
    source = """
import asyncio
from asyncio import Event as Ev
from collections import defaultdict

_RUNS = {}
LIMITS = {"a": 1}


class Steps:
    def __init__(self) -> None:
        self._locks = defaultdict(asyncio.Lock)
        self._done: dict[str, Ev] = {}
        self._ready = Ev()
        self._count = 0

    async def once(self) -> None:
        lock = asyncio.Lock()  # a local: gone when the call returns
        self._later = asyncio.Event()


def helper(self) -> None:
    self._not_a_method = asyncio.Lock()
    done = asyncio.Event()
"""
    assert dict(in_process_state(source)) == {
        "_RUNS": "is a module-level mutable registry",
        "self._locks": "holds an asyncio Lock, Event or Semaphore",
        "self._done": "holds an asyncio Lock, Event or Semaphore",
        "self._ready": "holds an asyncio Lock, Event or Semaphore",
        "self._later": "holds an asyncio Lock, Event or Semaphore",
    }
