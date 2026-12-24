"""`apply_proposal` has the API end the session's task, once the tasks are written (`fact.api.routers.plan_endings`)."""

import json
from pathlib import Path
from urllib.parse import quote

import httpx
import pytest
from fact.core.gates import ProposedAnswer
from fact.core.plan_subjects import TaskAnswer
from fact.core.proposal import ApplyProposalInput, Proposal, ProposedTask
from fact.core.settings import Settings
from fact.worker.activities import task_status
from fact.worker.activities.apply_proposal import ApplyProposalActivities
from test_apply_proposal import EDITED, NumberingWriter, _registry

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
        activities = ApplyProposalActivities(Settings(), http, registry=_registry(tmp_path, "github"))
        await activities.apply_proposal(spec)

    path = f"/api/v1/projects/acme/tasks/{quote(key, safe='')}/plan-ending"
    given = proposal.model_dump(mode="json", include={"subject", "answer", "gate_answer"})
    # after the task it waits for, or is replaced by, exists
    assert posted == ([(path, {"run_id": "r1", **given}, 1)] if ended else [])
