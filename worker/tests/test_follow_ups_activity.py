"""`file_follow_ups`: the run's follow-ups filed as planned tasks or ideas, reported as the `follow_ups` step."""

from pathlib import Path

import httpx
import pytest
from fact.core.activity_contract import FileFollowUpsInput
from fact.core.proposal import Proposal, ProposedTask
from fact.core.settings import ProjectRef, Settings
from fact.core.tasks import TaskStatus
from fact.worker.activities import task_status
from fact.worker.activities.follow_ups import FollowUpActivities
from fact.worker.registry import StaticRegistry
from fact.worker.reporting import StepReporter
from pydantic import ValidationError

PROJECT_FILE = """name: acme
fact: "~0.8"
repositories:
  - full_name: acme/widget
    role: app
task_source:
  type: github
  repo: acme/widget
workflows:
  default: standard
"""
IDEAS = Proposal(
    create=[ProposedTask(ref="follow-up-1", title="Refactor it", idea=True, labels=["type:chore", "complexity:small"])]
)


class FakeWriter:
    """A task source that creates `#<n>` per task, or fails every create with `fail`."""

    def __init__(self, fail: Exception | None = None) -> None:
        self.created: list[list[str]] = []
        self.fail = fail

    async def find_marked(self, markers: list[str]) -> dict[str, str]:
        del markers
        return {}

    async def create(self, title: str, body: str, labels: list[str]) -> str:
        del title, body
        if self.fail is not None:
            raise self.fail
        self.created.append(labels)
        return f"gh:acme/widget#{len(self.created) + 10}"

    async def read_body(self, key: str) -> str:
        return key

    async def edit(self, key: str, *, title: str | None = None, body: str | None = None) -> None: ...

    async def set_parent(self, key: str, parent: str) -> None: ...

    async def add_blocker(self, key: str, blocker: str) -> None: ...

    async def set_labels(self, key: str, add: list[str], remove: list[str]) -> None: ...

    async def advance_status(self, key: str, status: TaskStatus) -> None: ...

    async def supersede(self, key: str, comment: str, marker: str) -> None: ...


def _activities(tmp_path: Path, client: httpx.AsyncClient) -> FollowUpActivities:
    repo = tmp_path / "widget"
    (repo / ".fact").mkdir(parents=True)
    (repo / ".fact" / "project.yaml").write_text(PROJECT_FILE, encoding="utf-8")
    registry = StaticRegistry([ProjectRef(name="acme", home="acme/widget", path=repo)])
    reporter = StepReporter("http://test", client, log_dir=tmp_path / "logs")
    return FollowUpActivities(reporter, Settings(), registry=registry)


def _spec(run_id: str, **extra: list[str]) -> FileFollowUpsInput:
    return FileFollowUpsInput(run_id=run_id, project="acme", stage_id="follow_ups", attempt=1, proposal=IDEAS, **extra)


async def _step(client: httpx.AsyncClient, run_id: str) -> dict:
    (step,) = [s for s in (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"] if s["stage_id"] == "follow_ups"]
    return step


async def test_it_files_the_ideas_and_lists_what_it_did_not_create_or_label(
    tmp_path: Path, client: httpx.AsyncClient, run_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    writer = FakeWriter()
    monkeypatch.setattr(task_status, "source_for", lambda *_: writer)

    result = await _activities(tmp_path, client).file_follow_ups(_spec(run_id, not_created=["Sixth"]))

    assert result.created == {"follow-up-1": "gh:acme/widget#11"}
    assert writer.created == [["type:chore", "fact:idea"]]  # `complexity:small` is not fact's
    step = await _step(client, run_id)
    assert step["outcome"] == "passed"
    assert step["outputs"]["created"] == result.created
    assert step["outputs"]["tasks"] == {"created": list(result.created.values()), "edited": []}  # the step panel's list
    assert step["outputs"]["not_created"] == ["Sixth"]
    assert "Sixth" in step["outputs"]["warning"] == result.warning
    assert "complexity:small" in result.warning


async def test_a_failure_to_create_is_a_warning_on_a_passed_step(
    tmp_path: Path, client: httpx.AsyncClient, run_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(task_status, "source_for", lambda *_: FakeWriter(fail=RuntimeError("GitHub is down")))

    result = await _activities(tmp_path, client).file_follow_ups(_spec(run_id))

    assert result.created == {}
    step = await _step(client, run_id)
    assert step["outcome"] == "passed"
    assert "GitHub is down" in step["outputs"]["warning"]


def test_its_input_refuses_a_ready_task() -> None:
    ready = Proposal(create=[ProposedTask(ref="follow-up-1", title="Ship it", ready=True)])
    with pytest.raises(ValidationError, match="never a ready task"):
        FileFollowUpsInput(run_id="r", project="acme", stage_id="follow_ups", attempt=1, proposal=ready)
