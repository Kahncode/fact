"""`file_follow_ups`: the run's follow-ups filed as one idea, reported as the `follow_ups` step."""

import json
import re
from pathlib import Path

import httpx
import pytest
from fact.core.activity_contract import FileFollowUpsInput
from fact.core.proposal import Proposal, ProposedTask, TaskEdit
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
IDEA = Proposal(
    create=[
        ProposedTask(ref="follow-ups", title="Follow-ups from T", body="Left by fact run.\n\n## A\n\nWhy.", idea=True)
    ]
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


def _spec(run_id: str, proposal: Proposal | None = IDEA, **extra: list[str]) -> FileFollowUpsInput:
    return FileFollowUpsInput(
        run_id=run_id, project="acme", stage_id="follow_ups", attempt=1, proposal=proposal, **extra
    )


async def _step(client: httpx.AsyncClient, run_id: str) -> dict:
    (step,) = [s for s in (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"] if s["stage_id"] == "follow_ups"]
    return step


async def test_it_files_the_idea_and_lists_the_refused_answers(
    tmp_path: Path, client: httpx.AsyncClient, run_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    writer = FakeWriter()
    monkeypatch.setattr(task_status, "source_for", lambda *_: writer)

    result = await _activities(tmp_path, client).file_follow_ups(_spec(run_id, rejected=["Ship it (status: extra)"]))

    assert result.created == {"follow-ups": "gh:acme/widget#11"}
    assert writer.created == [["fact:idea"]]  # and nothing else
    step = await _step(client, run_id)
    assert step["outcome"] == "passed"
    assert step["outputs"]["created"] == result.created
    assert step["outputs"]["tasks"] == {"created": list(result.created.values()), "edited": []}  # the step panel's list
    assert step["outputs"]["rejected"] == ["Ship it (status: extra)"]
    assert "not_created" not in step["outputs"]
    assert "Ship it" in step["outputs"]["warning"] == result.warning


async def test_a_failure_to_create_is_a_warning_on_a_passed_step(
    tmp_path: Path, client: httpx.AsyncClient, run_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(task_status, "source_for", lambda *_: FakeWriter(fail=RuntimeError("GitHub is down")))

    result = await _activities(tmp_path, client).file_follow_ups(_spec(run_id))

    assert result.created == {}
    step = await _step(client, run_id)
    assert step["outcome"] == "passed"
    assert "GitHub is down" in step["outputs"]["warning"]


@pytest.mark.parametrize(
    "proposal",
    [
        Proposal(create=[ProposedTask(ref="a", title="Ship it", ready=True)]),
        Proposal(create=[ProposedTask(ref="a", title="Plan it")]),  # planned
        Proposal(create=[ProposedTask(ref="a", title="A", idea=True), ProposedTask(ref="b", title="B", idea=True)]),
        Proposal(create=IDEA.create, edit=[TaskEdit(key="gh:acme/widget#3", title="Changed")]),
        Proposal(),
    ],
    ids=["ready", "planned", "two_ideas", "edit", "empty"],
)
def test_its_input_refuses_anything_but_one_idea(proposal: Proposal) -> None:
    with pytest.raises(ValidationError, match="exactly one idea"):
        FileFollowUpsInput(run_id="r", project="acme", stage_id="follow_ups", attempt=1, proposal=proposal)


MARKER = re.compile(r"<!-- fact:proposed \S+ -->")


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


async def test_the_idea_sends_one_task_filed_and_a_retry_creates_no_second(
    tmp_path: Path, client: httpx.AsyncClient, run_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    writer = MarkedWriter()
    monkeypatch.setattr(task_status, "source_for", lambda *_: writer)
    sent = await _file_twice(tmp_path, client, _spec(run_id))

    assert len(writer.made) == 1  # the retry finds the idea again by its marker
    keys = {(n["task_key"], n["dedupe_key"], n["link"]) for n in sent}
    assert keys == {
        ("gh:acme/widget#11", f"{run_id}:task_filed:gh:acme/widget#11", "/projects/acme/tasks/gh%3Aacme%2Fwidget%2311"),
    }  # the retry sends the same key, which the API keeps once
    assert [n["task_key"] for n in sent] == ["gh:acme/widget#11"] * 2
    assert {n["notification_type"] for n in sent} == {"task_filed"}
    assert (sent[0]["title"], sent[0]["body"]) == ("Follow-ups from T", "Left by fact run.\nWhy.")


@pytest.mark.parametrize(
    "case",
    [
        (None, MarkedWriter()),  # nothing to file: every answer was refused
        (IDEA, MarkedWriter(fail=RuntimeError("GitHub is down"))),  # the create fails
    ],
)
async def test_no_follow_up_or_a_failed_create_sends_none(
    tmp_path: Path,
    client: httpx.AsyncClient,
    run_id: str,
    monkeypatch: pytest.MonkeyPatch,
    case: tuple[Proposal | None, FakeWriter],
) -> None:
    proposal, writer = case
    monkeypatch.setattr(task_status, "source_for", lambda *_: writer)
    assert await _file_twice(tmp_path, client, _spec(run_id, proposal, rejected=["Ship it (status: extra)"])) == []


async def test_a_failed_notification_leaves_the_step_passed(
    tmp_path: Path, client: httpx.AsyncClient, run_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(task_status, "source_for", lambda *_: MarkedWriter())
    sent = await _file_twice(tmp_path, client, _spec(run_id), status=500)

    assert [n["task_key"] for n in sent] == ["gh:acme/widget#11"] * 2  # tried on each attempt, refused each time
    step = await _step(client, run_id)
    assert step["outcome"] == "passed"
    assert step["outputs"]["created"] == {"follow-ups": "gh:acme/widget#11"}
