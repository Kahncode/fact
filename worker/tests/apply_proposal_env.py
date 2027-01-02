"""What the tests of `apply_proposal` share: task sources that record what is written, and a project's registry."""

import re
from pathlib import Path

from fact.core.settings_sections import ProjectRef
from fact.core.tasks import TaskStatus
from fact.worker.registry import StaticRegistry

PROJECT_FILE = """name: acme
fact: "~0.8"
repositories:
  - full_name: acme/widget
    role: app
task_source:
  type: {source_type}
{extra}"""
EDITED = "gh:acme/widget#1"


class FakeWriter:
    """A task source that creates `#2` for every task and records the edits."""

    def __init__(self) -> None:
        self.edits: list[str] = []

    async def find_marked(self, markers: list[str]) -> dict[str, str]:
        del markers
        return {}

    async def create(self, title: str, body: str, labels: list[str]) -> str:
        del title, body, labels
        return "gh:acme/widget#2"

    async def read_body(self, key: str) -> str:
        return key

    async def edit(self, key: str, *, title: str | None = None, body: str | None = None) -> None:
        del title, body
        self.edits.append(key)

    async def set_parent(self, key: str, parent: str) -> None: ...

    async def add_blocker(self, key: str, blocker: str) -> None: ...

    async def set_labels(self, key: str, add: list[str], remove: list[str]) -> None: ...

    async def advance_status(self, key: str, status: TaskStatus) -> None: ...

    async def tracks(self, key: str) -> bool:
        return bool(key)

    async def close_with(self, key: str, comment: str, marker: str, *, completed: bool = False) -> None: ...


def _registry(tmp_path: Path, source_type: str) -> StaticRegistry:
    repo = tmp_path / "widget"
    (repo / ".fact").mkdir(parents=True)
    extra = "  repo: acme/widget\n" if source_type == "github" else ""
    (repo / ".fact" / "project.yaml").write_text(
        PROJECT_FILE.format(source_type=source_type, extra=extra), encoding="utf-8"
    )
    return StaticRegistry([ProjectRef(name="acme", home="acme/widget", path=repo)])


MARKER = re.compile(r"<!-- fact:proposed \S+ -->")


class NumberingWriter(FakeWriter):
    """Creates `#2`, `#3`, ... in turn; finds again what an earlier attempt created, as its marker does."""

    def __init__(self) -> None:
        super().__init__()
        self.made: dict[str, str] = {}

    async def find_marked(self, markers: list[str]) -> dict[str, str]:
        return {m: self.made[m] for m in markers if m in self.made}

    async def create(self, title: str, body: str, labels: list[str]) -> str:
        del title, labels
        key = f"gh:acme/widget#{len(self.made) + 2}"
        found = MARKER.search(body)
        assert found is not None
        self.made[found.group()] = key
        return key
