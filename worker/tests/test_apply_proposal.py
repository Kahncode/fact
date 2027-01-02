"""`apply_proposal`: the runner writes a planning proposal through the task source, then hydrates what it wrote."""

import json
from pathlib import Path

import httpx
import pytest
from apply_proposal_env import EDITED, FakeWriter, NumberingWriter, _checkouts
from fact.core.github import github_client
from fact.core.proposal import Proposal, ProposedTask, TaskEdit
from fact.core.proposal_writes import ApplyProposalInput
from fact.core.settings import Settings
from fact.core.started_tasks import STARTED_TASK_ERROR
from fact.worker.activities import task_status
from fact.worker.activities.apply_proposal import ApplyProposalActivities
from temporalio.exceptions import ApplicationError

SPEC = ApplyProposalInput(
    run_id="r1",
    project="acme",
    proposal=Proposal(create=[ProposedTask(ref="a", title="A", ready=True)], edit=[TaskEdit(key=EDITED, title="B")]),
)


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
        activities = ApplyProposalActivities(Settings(), http, checkouts=_checkouts(tmp_path, "github"))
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
        activities = ApplyProposalActivities(Settings(), http, checkouts=_checkouts(tmp_path, "github"))
        with pytest.raises(ApplicationError) as err:
            await activities.apply_proposal(SPEC)

    assert asked == [[EDITED]]
    assert (err.value.type, err.value.non_retryable) == (STARTED_TASK_ERROR, True)
    assert EDITED in str(err.value)
    assert "impl-1" in str(err.value)
    assert (writer.made, writer.edits) == ({}, [])  # nothing created, nothing edited


async def test_a_source_that_cannot_create_tasks_is_refused(tmp_path: Path) -> None:
    activities = ApplyProposalActivities(Settings(), checkouts=_checkouts(tmp_path, "files"))
    with pytest.raises(ApplicationError) as err:
        await activities.apply_proposal(SPEC)
    assert err.value.non_retryable


REPORTED = Proposal(
    create=[
        ProposedTask(ref="a", title="fix(api): check the origin", body="## Goal\n\nCheck it.\nAlways.\n\nMore.\nLast."),
        ProposedTask(ref="b", title="fix(web): escape the title"),
    ],
    edit=[TaskEdit(key=EDITED, title="B")],
)


async def test_an_apply_tells_no_one_what_it_filed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(task_status, "source_for", lambda *_, **__: NumberingWriter())
    posted: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        posted.append(request.url.path)
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        activities = ApplyProposalActivities(Settings(), http, checkouts=_checkouts(tmp_path, "github"))
        await activities.apply_proposal(ApplyProposalInput(run_id="r1", project="acme", proposal=REPORTED))

    assert not [path for path in posted if path.endswith("/notifications")]  # whoever committed knows; `report` says it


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


@pytest.mark.real_betterleaks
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
        activities = ApplyProposalActivities(Settings(), http, checkouts=_checkouts(tmp_path, "github"))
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
