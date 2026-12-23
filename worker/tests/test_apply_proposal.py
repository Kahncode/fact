"""`apply_proposal`: the control worker writes a planning proposal through the task source, then hydrates what it wrote."""

import json
import re
from pathlib import Path

import httpx
import pytest
from fact.core.github import github_client
from fact.core.plan_subjects import TaskAnswer
from fact.core.proposal import ApplyProposalInput, Proposal, ProposedTask, TaskEdit
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.core.started_tasks import STARTED_TASK_ERROR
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
{extra}"""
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

    async def supersede(self, key: str, comment: str, marker: str) -> None: ...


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
    monkeypatch.setattr(task_status, "source_for", lambda *_, **__: writer)
    hydrated: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/hydrate"):
            hydrated.append(request.url.raw_path.decode())
        return httpx.Response(200, json={"runs": []})  # no task started

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        activities = ApplyProposalActivities(Settings(), http, registry=_registry(tmp_path, "github"))
        result = await activities.apply_proposal(SPEC)

    assert result.created == {"a": "gh:acme/widget#2"}
    assert writer.edits == [EDITED]
    assert hydrated == ["/api/v1/tasks/gh:acme/widget%232/hydrate", "/api/v1/tasks/gh:acme/widget%231/hydrate"]


async def test_a_proposal_editing_a_task_a_run_started_meanwhile_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    writer = NumberingWriter()
    monkeypatch.setattr(task_status, "source_for", lambda *_, **__: writer)
    asked: list[list[str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/projects/acme/started-tasks"
        asked.append(request.url.params.get_list("key"))
        return httpx.Response(
            200,
            json={
                "runs": [{"task_key": EDITED, "run_id": "impl-1", "open": True, "created_at": "2026-12-01T00:00:00Z"}]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        activities = ApplyProposalActivities(Settings(), http, registry=_registry(tmp_path, "github"))
        with pytest.raises(ApplicationError) as err:
            await activities.apply_proposal(SPEC)

    assert asked == [[EDITED]]
    assert (err.value.type, err.value.non_retryable) == (STARTED_TASK_ERROR, True)
    assert EDITED in str(err.value)
    assert "impl-1" in str(err.value)
    assert (writer.made, writer.edits) == ({}, [])  # nothing created, nothing edited


@pytest.mark.parametrize(
    ("subject", "answer", "ended"),
    [
        ("stays", None, False),
        ("goes_on", TaskAnswer(action="reschedule", instructions="Use the new API."), True),
        ("waits", None, True),
        ("replaced", None, True),
    ],
)
async def test_the_api_ends_the_sessions_task_once_the_tasks_are_written(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    subject: str,
    answer: TaskAnswer | None,
    ended: bool,  # noqa: FBT001
) -> None:
    writer = NumberingWriter()
    monkeypatch.setattr(task_status, "source_for", lambda *_, **__: writer)
    posted: list[tuple[str, dict[str, object], int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/plan-ending"):
            posted.append((request.url.raw_path.decode(), json.loads(request.content), len(writer.made)))
        return httpx.Response(200, json={"runs": []})

    proposal = Proposal(create=[ProposedTask(ref="a", title="A")], subject=subject, answer=answer)
    spec = ApplyProposalInput(run_id="r1", project="acme", proposal=proposal, task_key=EDITED)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        activities = ApplyProposalActivities(Settings(), http, registry=_registry(tmp_path, "github"))
        await activities.apply_proposal(spec)

    path = "/api/v1/projects/acme/tasks/gh%3Aacme%2Fwidget%231/plan-ending"
    body = {"run_id": "r1", "subject": subject, "answer": answer and answer.model_dump(mode="json")}
    assert posted == ([(path, body, 1)] if ended else [])  # after the task it waits for, or is replaced by, exists


async def test_a_source_that_cannot_create_tasks_is_refused(tmp_path: Path) -> None:
    activities = ApplyProposalActivities(Settings(), registry=_registry(tmp_path, "files"))
    with pytest.raises(ApplicationError) as err:
        await activities.apply_proposal(SPEC)
    assert err.value.non_retryable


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


REPORTED = Proposal(
    create=[
        ProposedTask(ref="a", title="fix(api): check the origin", body="## Goal\n\nCheck it.\nAlways.\n\nMore.\nLast."),
        ProposedTask(ref="b", title="fix(web): escape the title"),
    ],
    edit=[TaskEdit(key=EDITED, title="B")],
)


async def _apply(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, spec: ApplyProposalInput) -> list[dict[str, object]]:
    """Apply `spec` twice (a retried Apply); return the bodies posted to the notifications API."""
    monkeypatch.setattr(task_status, "source_for", lambda *_, **__: NumberingWriter())
    sent: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/notifications"):
            sent.append(json.loads(request.content))
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        activities = ApplyProposalActivities(Settings(), http, registry=_registry(tmp_path, "github"))
        await activities.apply_proposal(spec)
        await activities.apply_proposal(spec)
    return sent


async def test_an_unattended_apply_files_one_notification_per_task_created(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = await _apply(
        tmp_path, monkeypatch, ApplyProposalInput(run_id="r1", project="acme", proposal=REPORTED, notify=True)
    )

    first = {(n["task_key"], n["dedupe_key"], n["link"]) for n in sent}
    assert first == {
        ("gh:acme/widget#2", "r1:task_filed:gh:acme/widget#2", "/projects/acme/tasks/gh%3Aacme%2Fwidget%232"),
        ("gh:acme/widget#3", "r1:task_filed:gh:acme/widget#3", "/projects/acme/tasks/gh%3Aacme%2Fwidget%233"),
    }  # the retry sends the same keys again, which the API keeps once; the edit sends none
    assert len(sent) == 2 * len(first)  # each attempt sent both
    assert {n["notification_type"] for n in sent} == {"task_filed"}
    assert sent[0]["title"] == "fix(api): check the origin"
    assert sent[0]["body"] == "Check it.\nAlways.\nMore."


@pytest.mark.parametrize(
    "spec",
    [
        ApplyProposalInput(run_id="r1", project="acme", proposal=REPORTED),  # a person's Apply
        ApplyProposalInput(run_id="r1", project="acme", proposal=Proposal(), notify=True),  # a clean report
    ],
)
async def test_a_persons_apply_or_an_empty_proposal_files_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, spec: ApplyProposalInput
) -> None:
    assert await _apply(tmp_path, monkeypatch, spec) == []


GITHUB_TOKEN = "ghp_" + "Zx9Qw3Er7Ty1Ui5Op2As6Df0Gh4Jk8Lm3Nb7Vc"[:36]  # made up


class PostingWriter(NumberingWriter):
    """Posts each issue it creates to GitHub through the scrubbing client, as `GitHubIssueCreates` does."""

    def __init__(self) -> None:
        super().__init__()
        self.posted: list[bytes] = []

    async def create(self, title: str, body: str, labels: list[str]) -> str:
        def github(request: httpx.Request) -> httpx.Response:
            self.posted.append(request.content)
            return httpx.Response(201, json={"number": 2})

        transport = httpx.MockTransport(github)
        async with github_client("installation-token", api_url="https://gh.test", transport=transport) as gh:
            await gh.post("/repos/acme/widget/issues", json={"title": title, "body": body, "labels": labels})
        return await super().create(title, body, labels)


async def test_a_secret_scrubbed_from_an_issue_it_files_notifies_the_project_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    writer = PostingWriter()
    monkeypatch.setattr(task_status, "source_for", lambda *_, **__: writer)
    sent: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/notifications"):
            sent.append(json.loads(request.content))
        return httpx.Response(200, json={})

    spec = ApplyProposalInput(
        run_id="r1", project="acme", proposal=Proposal(create=[ProposedTask(ref="a", title="A", body=GITHUB_TOKEN)])
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        activities = ApplyProposalActivities(Settings(), http, registry=_registry(tmp_path, "github"))
        await activities.apply_proposal(spec)
        await activities.apply_proposal(spec)  # a retried Apply: finds its issue, posts nothing, sends nothing

    (posted,) = writer.posted
    assert GITHUB_TOKEN.encode() not in posted
    assert b"[scrubbed]" in posted
    (notification,) = sent
    assert notification["notification_type"] == "secret_scrubbed"
    assert notification["dedupe_key"] == "r1:secret_scrubbed:apply_proposal"
    assert notification["severity"] == "warning"  # a token shape, no secret fact holds
    assert "the issue body on acme/widget" in str(notification["body"])
    assert GITHUB_TOKEN not in json.dumps(sent)
