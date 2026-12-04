"""`file_follow_ups`: the run's follow-ups filed as planned tasks or ideas, reported as the `follow_ups` step."""

import json
import re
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


def _activities(tmp_path: Path, client: httpx.AsyncClient, http: httpx.AsyncClient | None = None) -> FollowUpActivities:
    repo = tmp_path / "widget"
    (repo / ".fact").mkdir(parents=True)
    (repo / ".fact" / "project.yaml").write_text(PROJECT_FILE, encoding="utf-8")
    registry = StaticRegistry([ProjectRef(name="acme", home="acme/widget", path=repo)])
    reporter = StepReporter("http://test", client, log_dir=tmp_path / "logs")
    return FollowUpActivities(reporter, Settings(), http, registry=registry)


def _spec(run_id: str, proposal: Proposal = IDEAS, **extra: list[str]) -> FileFollowUpsInput:
    return FileFollowUpsInput(
        run_id=run_id, project="acme", stage_id="follow_ups", attempt=1, proposal=proposal, **extra
    )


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


MARKER = re.compile(r"<!-- fact:proposed \S+ -->")
TWO = Proposal(
    create=[
        ProposedTask(ref="follow-up-1", title="refactor(api): split it", body="## What\n\nSplit it.\nWhy."),
        ProposedTask(ref="follow-up-2", title="feat(web): an idea", idea=True),
    ]
)


class MarkedWriter(FakeWriter):
    """Creates `#11`, `#12`, ... in turn; finds again what an earlier attempt created, as its marker does."""

    def __init__(self, fail: Exception | None = None) -> None:
        super().__init__(fail)
        self.made: dict[str, str] = {}

    async def find_marked(self, markers: list[str]) -> dict[str, str]:
        return {m: self.made[m] for m in markers if m in self.made}

    async def create(self, title: str, body: str, labels: list[str]) -> str:
        key = await super().create(title, body, labels)
        found = MARKER.search(body)
        assert found is not None
        self.made[found.group()] = key
        return key


async def _file_twice(
    tmp_path: Path, client: httpx.AsyncClient, spec: FileFollowUpsInput, status: int = 200
) -> list[dict[str, object]]:
    """File `spec` twice (a retried activity); return the bodies posted to the notifications API."""
    sent: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/notifications"):
            sent.append(json.loads(request.content))
            return httpx.Response(status, json={})
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        activities = _activities(tmp_path, client, http)
        await activities.file_follow_ups(spec)
        await activities.file_follow_ups(spec)
    return sent


async def test_each_follow_up_created_sends_one_task_filed(
    tmp_path: Path, client: httpx.AsyncClient, run_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(task_status, "source_for", lambda *_: MarkedWriter())
    sent = await _file_twice(tmp_path, client, _spec(run_id, TWO))

    keys = {(n["task_key"], n["dedupe_key"], n["link"]) for n in sent}
    assert keys == {
        ("gh:acme/widget#11", f"{run_id}:task_filed:gh:acme/widget#11", "/projects/acme/tasks/gh%3Aacme%2Fwidget%2311"),
        ("gh:acme/widget#12", f"{run_id}:task_filed:gh:acme/widget#12", "/projects/acme/tasks/gh%3Aacme%2Fwidget%2312"),
    }  # the retry finds both tasks again and sends the same keys, which the API keeps once
    assert len(sent) == 2 * len(keys)
    assert {n["notification_type"] for n in sent} == {"task_filed"}
    assert (sent[0]["title"], sent[0]["body"]) == ("refactor(api): split it", "Split it.\nWhy.")


@pytest.mark.parametrize(
    "case",
    [
        (Proposal(), MarkedWriter()),  # nothing to file
        (TWO, MarkedWriter(fail=RuntimeError("GitHub is down"))),  # the create fails
    ],
)
async def test_no_follow_up_or_a_failed_create_sends_none(
    tmp_path: Path,
    client: httpx.AsyncClient,
    run_id: str,
    monkeypatch: pytest.MonkeyPatch,
    case: tuple[Proposal, FakeWriter],
) -> None:
    proposal, writer = case
    monkeypatch.setattr(task_status, "source_for", lambda *_: writer)
    assert await _file_twice(tmp_path, client, _spec(run_id, proposal, not_created=["Sixth"])) == []


async def test_a_failed_notification_leaves_the_step_passed(
    tmp_path: Path, client: httpx.AsyncClient, run_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(task_status, "source_for", lambda *_: MarkedWriter())
    sent = await _file_twice(tmp_path, client, _spec(run_id, TWO), status=500)

    assert len(sent) == 2 * len(TWO.create)  # tried on each attempt, refused each time
    step = await _step(client, run_id)
    assert step["outcome"] == "passed"
    assert step["outputs"]["created"] == {"follow-up-1": "gh:acme/widget#11", "follow-up-2": "gh:acme/widget#12"}
