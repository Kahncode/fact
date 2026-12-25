"""Shared by the tests of how a chat on a task ends: a held issue of acme's, its chat's run and a run at its gate."""

from datetime import UTC, datetime

from fact.core.conversation_models import TaskMessage
from fact.core.models import RunOutputRow, Step
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import MirrorGitHub
from sqlalchemy import select
from task_repo import LATER, PROJECT, TASK_REPO

HELD = f"gh:{TASK_REPO}#{LATER}"
TASK_PATH = f"/api/v1/projects/{PROJECT}/tasks/gh:{TASK_REPO}%23{LATER}"
NEEDS_HUMAN = "fact:needs-human"
HOME = "acme/home"  # the project's repository, where its runs open their PRs
PR = 9


def hold(github: MirrorGitHub) -> None:
    """Hold the task, as a run's end does."""
    github.issues[LATER].labels.append(NEEDS_HUMAN)


async def add_run(  # noqa: PLR0913 - the run's facts
    client: AsyncClient, workflow_id: str, trigger: str, status: str, task_key: str = HELD, *, project: str = PROJECT
) -> dict:
    """Record a run of the held task (or of `task_key`, of `project`), `status` (`running`, `waiting`), and return it."""
    body = {"workflow_id": workflow_id, "project": project, "task_key": task_key, "workflow_type": "standard"}
    run = (await client.post("/api/v1/run-records", json={**body, "trigger": trigger})).json()
    await client.patch(f"/api/v1/runs/{run['id']}", json={"status": status, "started_at": "2026-11-01T00:00:00Z"})
    return run


async def chat(app: FastAPI, client: AsyncClient, proposal: dict) -> dict:
    """Open the task's chat: a planning run going, a message said in it, its proposal stored."""
    run = await add_run(client, "chat-1", "plan", "running")
    async with app.state.sessions() as session:
        project_id = run["project_id"]
        at = datetime(2026, 11, 1, tzinfo=UTC)
        message = {"author_type": "person", "author": "sam", "source": "session", "body": "Retry it?", "at": at}
        session.add(TaskMessage(project_id=project_id, task_key=HELD, run_id=run["id"], key="m1", **message))
        session.add(RunOutputRow(run_id=run["id"], key="proposal", output_type="proposal", data=proposal))
        await session.commit()
    return run


async def gated(app: FastAPI, client: AsyncClient) -> dict:
    """Record a run of the task waiting at a gate, its change set open with PR #9, and return it."""
    run = await add_run(client, "impl-1", "manual", "waiting")
    await open_change_set(app, run["id"], (HOME, PR))
    return run


async def open_change_set(app: FastAPI, run_id: str, *prs: tuple[str, int]) -> None:
    """Store the run's open change set, holding the PRs `(repository, number)`, whatever repository they name."""
    data = {"prs": [{"repo": r, "number": n, "url": f"https://github.com/{r}/pull/{n}"} for r, n in prs]}
    async with app.state.sessions() as session:
        session.add(RunOutputRow(run_id=run_id, key="change_set", output_type="change_set", state="open", data=data))
        await session.commit()


GATE = "needs_human-1"


async def gate_chat(app: FastAPI, client: AsyncClient, at_gate: dict) -> dict:
    """Open the gate the run `at_gate` waits at, and record its chat's run, going."""
    async with app.state.sessions() as session:
        gate = Step(run_id=at_gate["id"], stage_id="needs_human", executor="gate", status="waiting")
        gate.outputs = {"gate_id": GATE}
        session.add(gate)
        await session.commit()
    return await add_run(client, "gate-chat-1", "plan", "running", f"fact:{PROJECT}/gate-{at_gate['id']}.{GATE}")


async def proposal_state(app: FastAPI, run_id: str) -> str | None:
    """Return the state of the run's `proposal` output: `answered` once an answer settled its chat."""
    query = select(RunOutputRow.state).where(RunOutputRow.run_id == run_id, RunOutputRow.key == "proposal")
    async with app.state.sessions() as session:
        return await session.scalar(query)
