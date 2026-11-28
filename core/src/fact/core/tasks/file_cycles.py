"""Dependency cycles among file tasks, which `FileTaskSource.validate` reports."""

from typing import TYPE_CHECKING

from fact.core.tasks.base import FILE_PREFIX

if TYPE_CHECKING:
    from fact.core.tasks.files import _Entry

KEY_PREFIX = FILE_PREFIX


def cycle_errors(entries: dict[str, _Entry]) -> list[str]:
    errors: list[str] = []
    state: dict[str, int] = {}  # 1 = on the current path, 2 = finished

    def visit(key: str, path: list[str]) -> None:
        state[key] = 1
        for dep in entries[key].task.depends_on:
            dk = KEY_PREFIX + dep
            if dk not in entries:
                continue
            if state.get(dk) == 1:
                cycle = [*path[path.index(dk) :], dk]
                errors.append("dependency cycle: " + " -> ".join(k.removeprefix(KEY_PREFIX) for k in cycle))
            elif dk not in state:
                visit(dk, [*path, dk])
        state[key] = 2

    for key in entries:
        if key not in state:
            visit(key, [key])
    return errors
