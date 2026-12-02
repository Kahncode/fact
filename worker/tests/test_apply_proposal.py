"""`apply_proposal`: the control worker writes a planning proposal through the task source, then hydrates what it wrote."""

from pathlib import Path

import httpx
import pytest
from fact.core.activity_contract import ApplyProposalInput
from fact.core.proposal import Proposal, ProposedTask, TaskEdit
from fact.core.settings import ProjectRef, Settings
from fact.core.tasks import TaskStatus
from fact.worker.activities import task_status
from fact.worker.activities.apply_proposal import ApplyProposalActivities
from fact.worker.registry import StaticRegistry
from temporalio.exceptions import ApplicationError

PROJECT_FILE = """name: acme
fact: "~0.8"
repositories:
  - full_name: acme/widget
    role: app
task_source:
  type: {source_type}
{extra}workflows:
  default: standard
"""
EDITED = "gh:acme/widget#1"
SPEC = ApplyProposalInput(
    run_id="r1",
    project="acme",
    proposal=Proposal(create=[ProposedTask(ref="a", title="A", ready=True)], edit=[TaskEdit(key=EDITED, title="B")]),
)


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


def _registry(tmp_path: Path, source_type: str) -> StaticRegistry:
    repo = tmp_path / "widget"
    (repo / ".fact").mkdir(parents=True)
    extra = "  repo: acme/widget\n" if source_type == "github" else ""
    (repo / ".fact" / "project.yaml").write_text(
        PROJECT_FILE.format(source_type=source_type, extra=extra), encoding="utf-8"
    )
    return StaticRegistry([ProjectRef(name="acme", home="acme/widget", path=repo)])


async def test_it_writes_the_proposal_and_hydrates_each_task_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    writer = FakeWriter()
    monkeypatch.setattr(task_status, "source_for", lambda *_: writer)
    hydrated: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hydrated.append(request.url.raw_path.decode())
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        activities = ApplyProposalActivities(Settings(), http, registry=_registry(tmp_path, "github"))
        result = await activities.apply_proposal(SPEC)

    assert result.created == {"a": "gh:acme/widget#2"}
    assert writer.edits == [EDITED]
    assert hydrated == ["/api/v1/tasks/gh:acme/widget%232/hydrate", "/api/v1/tasks/gh:acme/widget%231/hydrate"]


async def test_a_source_that_cannot_create_tasks_is_refused(tmp_path: Path) -> None:
    activities = ApplyProposalActivities(Settings(), registry=_registry(tmp_path, "files"))
    with pytest.raises(ApplicationError) as err:
        await activities.apply_proposal(SPEC)
    assert err.value.non_retryable
