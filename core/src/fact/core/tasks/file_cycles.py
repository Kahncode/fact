"""Dependency cycles among file tasks, which `FileTaskSource.validate` reports."""

from collections.abc import Mapping

from fact.core.tasks.base import FILE_PREFIX
from fact.core.types import Task


def cycle_errors(tasks: Mapping[str, Task]) -> list[str]:
    """Report each dependency cycle among `tasks` (by key); a dependency outside `tasks` is ignored."""
    errors: list[str] = []
    state: dict[str, int] = {}  # 1 = on the current path, 2 = finished

    def visit(key: str, path: list[str]) -> None:
        state[key] = 1
        for dep in tasks[key].depends_on:
            dk = FILE_PREFIX + dep
            if dk not in tasks:
                continue
            if state.get(dk) == 1:
                cycle = [*path[path.index(dk) :], dk]
                errors.append("dependency cycle: " + " -> ".join(k.removeprefix(FILE_PREFIX) for k in cycle))
            elif dk not in state:
                visit(dk, [*path, dk])
        state[key] = 2

    for key in tasks:
        if key not in state:
            visit(key, [key])
    return errors
