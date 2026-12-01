"""File task source: reads the markdown task files in `tasks/` (format in `tasks/README.md`)."""

import asyncio
import re
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

import yaml
from fact.core.logging import get_logger
from fact.core.tasks.base import FILE_PREFIX, ReadyItem, TaskStatus
from fact.core.tasks.file_cycles import cycle_errors
from fact.core.tasks.front_matter import split_front_matter
from fact.core.tasks.views import TaskView, is_running, open_state
from fact.core.types import PRRef, Task
from pydantic import ValidationError

log = get_logger(__name__)

KEY_PREFIX = FILE_PREFIX
STATUSES = ("planned", "ready", "done")
_ID_RE = re.compile(r"^M(\d+)-(\d+)$")
_FILE_RE = re.compile(r"^(\d+)-.+\.md$")
_CRITERION_RE = re.compile(r"^\s*-\s*\[[ xX]\]\s*(.+?)\s*$")


@dataclass(frozen=True)
class _Entry:
    task: Task
    status: str
    moved: bool = False


def file_criteria(body: str) -> list[str]:
    """Checklist items under a task file's `## Acceptance criteria`, up to the next `## ` heading."""
    found: list[str] = []
    in_section = False
    for line in body.splitlines():
        if line.startswith("## "):
            in_section = line[3:].strip().lower() == "acceptance criteria"
        elif in_section and (m := _CRITERION_RE.match(line)):
            found.append(m.group(1))
    return found


def _parse(path: Path, rel: str) -> _Entry:
    meta, body = split_front_matter(path.read_text(encoding="utf-8-sig"))
    if "title" not in meta:
        msg = "front matter has no title"
        raise ValueError(msg)
    task_id = str(meta.get("id", ""))
    task = Task(
        key=KEY_PREFIX + task_id,
        id=task_id,
        title=str(meta["title"]),
        body=body.replace("\r\n", "\n"),
        acceptance_criteria=file_criteria(body),
        type=meta.get("type", "feature"),
        complexity=meta.get("complexity", "standard"),
        priority=meta.get("priority") or "medium",
        depends_on=[str(d) for d in meta.get("depends_on") or []],
        path=rel,
        require_plan_approval=meta.get("require_plan_approval"),
    )
    return _Entry(task, str(meta.get("status", "")), moved=bool(meta.get("moved_to")))


def _milestone_num(task_id: str) -> tuple[int, int] | None:
    m = _ID_RE.match(task_id)
    return (int(m.group(1)), int(m.group(2))) if m else None


def _is_finished(dep: str, entries: dict[str, _Entry]) -> bool:
    """
    Tell whether a missing id is a finished task, whose file was deleted.

    It counts as done if it could have existed: its number is below the highest remaining in its milestone, or its milestone is below the
    highest milestone still present. An id past both (a typo) is unknown.
    """
    wanted = _milestone_num(dep)
    if wanted is None:
        return False
    present = [p for e in entries.values() if (p := _milestone_num(e.task.id))]
    same = [num for mil, num in present if mil == wanted[0]]
    if same:
        return wanted[1] < max(same)
    return bool(present) and wanted[0] < max(mil for mil, _ in present)


class FileTaskSource:
    """
    Task files live at `<root>/<folder>/<milestone>/<NN>-<slug>.md`. Every call re-reads the files.

    Implements `TaskSource`. The write-back methods only log: a file task's state lives in its file and in fact's DB.
    """

    def __init__(self, root: Path, folder: str = "tasks") -> None:
        self.root = root
        self.folder = folder

    def _scan(self) -> tuple[list[_Entry], list[str]]:
        entries: list[_Entry] = []
        errors: list[str] = []
        for path in sorted((self.root / self.folder).glob("*/*.md")):
            m = _FILE_RE.match(path.name)
            if m is None:
                continue
            rel = path.relative_to(self.root).as_posix()
            try:
                entry = _parse(path, rel)
            except (ValueError, ValidationError, yaml.YAMLError) as e:
                errors.append(f"{rel}: {e}".replace("\n", " "))
                continue
            if entry.moved:
                continue
            expected = f"{path.parent.name}-{m.group(1)}"
            if entry.task.id != expected:
                errors.append(f"{rel}: id {entry.task.id!r} does not match its file name (expected {expected})")
            entries.append(entry)
        return entries, errors

    def _entries(self) -> dict[str, _Entry]:
        by_key: dict[str, _Entry] = {}
        for e in self._scan()[0]:
            by_key.setdefault(e.task.key, e)
        return by_key

    def all(self) -> list[Task]:
        """Every parsable task, in folder and file order. Use `validate()` to find the broken ones."""
        return [e.task for e in self._scan()[0]]

    def find(self, key: str) -> Task | None:
        entry = self._entries().get(key)
        return entry.task if entry else None

    async def get(self, key: str) -> Task | None:
        return await asyncio.to_thread(self.find, key)

    async def is_closed(self, key: str) -> bool:
        """Tell whether the task is closed: a file task is closed once its file is gone (finished) or its status is `done`."""
        status = await asyncio.to_thread(self.status, key)
        return status in {None, "done"}

    def status(self, key: str) -> str | None:
        entry = self._entries().get(key)
        return entry.status if entry else None

    @staticmethod
    def _dep_done(dep: str, entries: dict[str, _Entry]) -> bool:
        entry = entries.get(KEY_PREFIX + dep)
        if entry is None:
            return _is_finished(dep, entries)
        return entry.status == "done"

    def all_deps_done(self, task: Task) -> bool:
        """Check that every dependency is `done` or finished (its file is gone, see `validate`)."""
        entries = self._entries()
        return all(self._dep_done(d, entries) for d in task.depends_on)

    async def deps_done(self, task: Task) -> bool:
        return await asyncio.to_thread(self.all_deps_done, task)

    async def not_ready_ancestor(self, key: str) -> str | None:
        """None: file tasks have no parents."""
        del key
        return None

    def ready(self) -> list[Task]:
        """Tasks with status `ready` whose dependencies are all done."""
        entries = self._entries()
        return [
            e.task
            for e in entries.values()
            if e.status == "ready" and all(self._dep_done(d, entries) for d in e.task.depends_on)
        ]

    async def ready_items(self) -> list[ReadyItem]:
        """Tasks with status `ready`, with their dependency depth (`depths()`) and the dependencies not done yet."""

        def read() -> list[ReadyItem]:
            entries, depths = self._entries(), self.depths()
            items = []
            for e in entries.values():
                if e.status != "ready":
                    continue
                items.append(ReadyItem(e.task, depths.get(e.task.key, 0), self._waiting(e.task, entries)))
            return items

        return await asyncio.to_thread(read)

    @classmethod
    def _waiting(cls, task: Task, entries: dict[str, _Entry]) -> tuple[str, ...]:
        return tuple(KEY_PREFIX + d for d in task.depends_on if not cls._dep_done(d, entries))

    @classmethod
    def _view(cls, entry: _Entry, entries: dict[str, _Entry], running: Collection[str]) -> TaskView:
        """View a file task: no labels, parent nor holds, so its state comes from its status, dependencies and runs."""
        waiting = cls._waiting(entry.task, entries)
        running_now = is_running(entry.task.key, running)
        ready = entry.status == "ready"
        state = open_state(
            closed=entry.status == "done", needs_human=False, running=running_now, ready=ready, blocked_by=waiting
        )
        return TaskView(entry.task, state, waiting)

    async def list_open(self, running: Collection[str] = ()) -> list[TaskView]:
        """Every task whose status is not `done`, in folder and file order."""

        def read() -> list[TaskView]:
            entries = self._entries()
            return [self._view(e, entries, running) for e in entries.values() if e.status != "done"]

        return await asyncio.to_thread(read)

    async def view(self, key: str, running: Collection[str] = ()) -> TaskView | None:
        def read() -> TaskView | None:
            entries = self._entries()
            return self._view(entries[key], entries, running) if key in entries else None

        return await asyncio.to_thread(read)

    def depths(self) -> dict[str, int]:
        """
        Dependency depth of every task, by key: 0 without a dependency still in the folder, else one past the deepest.

        A cycle (which `validate` reports) is cut where it closes.
        """
        entries = self._entries()
        depth: dict[str, int] = {}

        def visit(key: str, path: set[str]) -> int:
            if key not in depth:
                deps = [KEY_PREFIX + d for d in entries[key].task.depends_on]
                known = [d for d in deps if d in entries and d not in path]
                depth[key] = max((visit(d, path | {key}) + 1 for d in known), default=0)
            return depth[key]

        for key in entries:
            visit(key, set())
        return depth

    def validate(self) -> list[str]:
        """Check the whole set. Returns error messages; an empty list means every task file is sound."""
        entries, errors = self._scan()
        seen: dict[str, _Entry] = {}
        for e in entries:
            if e.task.key in seen:
                errors.append(f"duplicate id {e.task.id}: {seen[e.task.key].task.path} and {e.task.path}")
            seen.setdefault(e.task.key, e)
            if e.status not in STATUSES:
                errors.append(f"{e.task.path}: invalid status {e.status!r} (use one of {', '.join(STATUSES)})")
        for e in seen.values():
            errors.extend(
                f"{e.task.path}: {e.task.id} depends on unknown task {d}"
                for d in e.task.depends_on
                if KEY_PREFIX + d not in seen and not _is_finished(d, seen)
            )
        errors.extend(cycle_errors({k: e.task for k, e in seen.items()}))
        return errors

    def mark_done(self, worktree: Path, key: str) -> str:
        """Delete the task's file under `worktree` and return its path: a finished file task is deleted, not marked."""
        entry = self._entries().get(key)
        if entry is None or entry.task.path is None:
            msg = f"unknown task {key}"
            raise KeyError(msg)
        (worktree / entry.task.path).unlink()
        return entry.task.path

    async def comment(self, key: str, text: str) -> None:
        log.info("task_write_back_skipped", source="files", action="comment", task_key=key, chars=len(text))

    async def set_labels(self, key: str, add: list[str], remove: list[str]) -> None:
        log.info("task_write_back_skipped", source="files", action="set_labels", task_key=key, add=add, remove=remove)

    async def write_context(self, key: str, section: str) -> None:
        log.info("task_write_back_skipped", source="files", action="write_context", task_key=key, chars=len(section))

    async def link_prs(self, key: str, prs: list[PRRef]) -> None:
        urls = [pr.url for pr in prs]
        log.info("task_write_back_skipped", source="files", action="link_prs", task_key=key, prs=urls)

    async def advance_status(self, key: str, status: TaskStatus) -> None:
        log.info("task_write_back_skipped", source="files", action="advance_status", task_key=key, status=status)

    async def close(self, key: str) -> None:
        log.info("task_write_back_skipped", source="files", action="close", task_key=key)
