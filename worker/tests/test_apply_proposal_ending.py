"""`apply_proposal` has the API end the session's task, once the tasks are written (`fact.api.routers.plan_endings`)."""

import json
from pathlib import Path
from urllib.parse import quote, unquote

import httpx
import pytest
from apply_proposal_env import EDITED, NumberingWriter, _checkouts
from fact.core.gates import ProposedAnswer
from fact.core.plan_closes import TaskClose
from fact.core.plan_subjects import TaskAnswer
from fact.core.proposal import Proposal, ProposedTask
from fact.core.proposal_writes import ApplyProposalInput, ApplyResult
from fact.core.settings import Settings
from fact.core.started_tasks import STARTED_TASK_ERROR
from fact.worker.activities import task_status
from fact.worker.activities.apply_proposal import ApplyProposalActivities
from temporalio.exceptions import ApplicationError

TASK = ProposedTask(ref="a", title="A")
SCHEDULED = "fact:acme/nightly"  # an internal task, not in the tracker
RESCHEDULE = TaskAnswer(action="reschedule", instructions="Use the new API.")
APPROVE = ProposedAnswer(decision="approve")


@pytest.mark.parametrize(
    ("key", "gate", "proposal", "ended"),
    [
        (EDITED, False, Proposal(create=[TASK], subject="stays"), False),
        (EDITED, False, Proposal(create=[TASK], subject="goes_on", answer=RESCHEDULE), True),
        (EDITED, False, Proposal(create=[TASK], subject="waits"), True),
        (EDITED, False, Proposal(create=[TASK], subject="replaced"), True),
        (EDITED, True, Proposal(create=[TASK], subject="replaced"), True),  # a gate's chat, on the gated run's task
        (SCHEDULED, True, Proposal(create=[TASK], subject="goes_on", gate_answer=APPROVE), True),  # its gate's answer
    ],
)
async def test_the_api_ends_the_sessions_task_once_the_tasks_are_written(  # noqa: PLR0913 - the case and its fixtures
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    key: str,
    gate: bool,
    proposal: Proposal,
    ended: bool,
) -> None:
    writer = NumberingWriter()
    monkeypatch.setattr(task_status, "source_for", lambda *_, **__: writer)
    posted: list[tuple[str, dict[str, object], int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/plan-ending"):
            posted.append((request.url.raw_path.decode(), json.loads(request.content), len(writer.made)))
        return httpx.Response(200, json={"runs": []})

    spec = ApplyProposalInput(run_id="r1", project="acme", proposal=proposal, task_key=key, gate=gate)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        activities = ApplyProposalActivities(Settings(), http, checkouts=_checkouts(tmp_path, "github"))
        await activities.apply_proposal(spec)

    path = f"/api/v1/projects/acme/tasks/{quote(key, safe='')}/plan-ending"
    given = proposal.model_dump(mode="json", include={"subject", "answer", "gate_answer"})
    # after the task it waits for, or is replaced by, exists
    assert posted == ([(path, {"run_id": "r1", "closes": False, **given}, 1)] if ended else [])


CLOSED = Proposal(
    create=[TASK],
    close=[
        TaskClose(key="gh:acme/widget#7", action="drop", reason="Repeats #2."),
        TaskClose(key="gh:acme/widget#8", action="done", reason="Shipped."),
    ],
)
SESSION = "fact:acme/plan-1"


class ClosingWriter(NumberingWriter):
    """Records the closes, and how many tasks were created before each; the tracker lacks `untracked`."""

    def __init__(self, untracked: str | None = None) -> None:
        super().__init__()
        self.untracked = untracked
        self.closed: list[tuple[str, bool, int]] = []

    async def tracks(self, key: str) -> bool:
        return key != self.untracked

    async def close_with(self, key: str, comment: str, marker: str, *, completed: bool = False) -> None:
        assert marker in comment
        self.closed.append((key, completed, len(self.made)))


async def _close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, writer: ClosingWriter, runs: list[dict[str, object]]
) -> tuple[list[str], ApplyResult]:
    """Commit `CLOSED` with `runs` started on its tasks; return the API's writes, in order, and the result."""
    monkeypatch.setattr(task_status, "source_for", lambda *_, **__: writer)
    posted: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            posted.append(unquote(request.url.raw_path.decode()))
        if request.url.path.endswith("/plan-ending"):
            assert json.loads(request.content)["closes"] is True
        return httpx.Response(200, json={"runs": runs})

    spec = ApplyProposalInput(run_id="r1", project="acme", proposal=CLOSED, task_key=SESSION, author="ada")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        activities = ApplyProposalActivities(Settings(), http, checkouts=_checkouts(tmp_path, "github"))
        return posted, await activities.apply_proposal(spec)


async def test_a_closed_task_is_read_back_and_its_chat_settled_by_the_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    writer = ClosingWriter()

    posted, result = await _close(tmp_path, monkeypatch, writer, [])

    dropped, done = result.closed
    assert writer.closed == [(dropped, False, 1), (done, True, 1)]
    assert posted == [
        *(f"/api/v1/tasks/{key}/hydrate" for key in ("gh:acme/widget#2", dropped, done)),
        *(f"/api/v1/projects/acme/tasks/{key}/plan-ending" for key in (dropped, done)),
    ]


@pytest.mark.parametrize("untracked", [None, "gh:acme/widget#8"])
async def test_a_task_that_may_not_be_closed_stops_the_apply_before_its_first_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, untracked: str | None
) -> None:
    writer = ClosingWriter(untracked)
    going = {"task_key": "gh:acme/widget#8", "run_id": "impl-1", "open": True, "created_at": "2026-12-01T00:00:00Z"}

    with pytest.raises(ApplicationError, match="gh:acme/widget#8") as err:
        await _close(tmp_path, monkeypatch, writer, [] if untracked else [going])

    assert err.value.type == STARTED_TASK_ERROR
    assert (writer.made, writer.closed) == ({}, [])
