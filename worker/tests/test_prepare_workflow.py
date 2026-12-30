"""
`fact.prepare_session` prepares a chat's session on its pool's runners, and removes it once its wait is over.

The workspace goes to the pool's past-cap queue (no slot), the rest to the runner that holds it; whether its first
message's run took it is the discard activity's to say.
"""

import uuid
from typing import Any

import pytest
from fact.core.activity_contract import (
    CAN_USE_HARNESS,
    DISCARD_PREPARED,
    PREPARE_AGENT,
    PREPARE_CHAT,
    RESTORE_SESSION,
    past_cap_queue,
)
from fact.core.prepared_sessions import DISCARD_MARGIN, PREPARE_WORKFLOW, PREPARED_TTL, PrepareInput
from fact.core.saved_sessions import SavedSession
from fact.core.session_inputs import SessionFileInput
from fact.core.step_inputs import AgentStepInput, CanUseHarnessInput
from fact.core.types import WorkspaceHandle, WorkspaceSpec
from fact.worker.loader import sandbox_runner
from fact.worker.prepare_workflow import chat_step, prepare_workflow
from interactive_workflows import Planning, PreparedEither, PreparedPlanning
from standard_inputs import run_input
from temporal_env import time_skipping_env
from temporalio import activity
from temporalio.worker import Worker

POOL = "acme"
RUNNER = "runner-acme-1"


class Runner:
    """The pool's runner: each activity it was called with, in order, and what it got."""

    def __init__(self, usable: set[str]) -> None:
        self.usable = usable
        self.calls: list[tuple[str, Any]] = []

    @activity.defn(name=PREPARE_CHAT)
    async def prepare_chat(self, spec: WorkspaceSpec) -> WorkspaceHandle:
        self.calls.append((PREPARE_CHAT, spec))
        return WorkspaceHandle(run_id=spec.run_id, root=f"/ws/{spec.run_id}", task_queue=RUNNER)

    @activity.defn(name=RESTORE_SESSION)
    async def restore_session(self, spec: SessionFileInput) -> None:
        self.calls.append((RESTORE_SESSION, spec))

    @activity.defn(name=CAN_USE_HARNESS)
    async def can_use_harness(self, spec: CanUseHarnessInput) -> bool:
        return spec.harness.name in self.usable

    @activity.defn(name=PREPARE_AGENT)
    async def prepare_agent(self, spec: AgentStepInput) -> bool:
        self.calls.append((PREPARE_AGENT, spec))
        return True

    @activity.defn(name=DISCARD_PREPARED)
    async def discard_prepared(self, handle: WorkspaceHandle) -> bool:
        self.calls.append((DISCARD_PREPARED, handle))
        return True


async def _prepare(
    workflows: dict[str, type], spec: PrepareInput, usable: set[str] | None = None
) -> tuple[bool, Runner, float]:
    env = await time_skipping_env()
    project = f"prep-{uuid.uuid4().hex[:8]}"
    cls = prepare_workflow(project, uuid.uuid4().hex, workflows)
    runner, queue = Runner(usable or set()), f"wf-{project}"
    fakes = [
        runner.prepare_chat,
        runner.can_use_harness,
        runner.restore_session,
        runner.prepare_agent,
        runner.discard_prepared,
    ]
    async with (
        Worker(env.client, task_queue=queue, workflows=[cls], workflow_runner=sandbox_runner()),
        Worker(env.client, task_queue=past_cap_queue(POOL), activities=[runner.prepare_chat]),
        Worker(env.client, task_queue=RUNNER, activities=fakes[1:]),
    ):
        before = await env.get_current_time()
        prepared = await env.client.execute_workflow(
            PREPARE_WORKFLOW, spec, id=f"prepare-{uuid.uuid4().hex[:8]}", task_queue=queue, result_type=bool
        )
        waited = (await env.get_current_time() - before).total_seconds()
    return prepared, runner, waited


def _spec(workflow: str = "prepared-planning", saved: SavedSession | None = None) -> PrepareInput:
    run = run_input("run-prepared").model_copy(update={"runner_pool": POOL, "resumed_session": saved})
    return PrepareInput(run=run, workflow=workflow)


async def test_a_new_chat_gets_its_folder_and_agent_and_loses_them_once_its_wait_is_over() -> None:
    prepared, runner, waited = await _prepare({"prepared-planning": PreparedPlanning}, _spec())

    assert prepared
    assert [name for name, _ in runner.calls] == [PREPARE_CHAT, PREPARE_AGENT, DISCARD_PREPARED]
    workspace, agent = runner.calls[0][1], runner.calls[1][1]
    assert workspace.run_id == "run-prepared"
    assert (workspace.light, workspace.chat) == (True, True)
    assert agent.resume_session_id is None
    assert agent.keep_alive_s == (PREPARED_TTL + DISCARD_MARGIN).total_seconds()
    assert waited >= (PREPARED_TTL + DISCARD_MARGIN).total_seconds()


async def test_a_drafts_chat_restores_its_saved_session_and_its_agent_resumes_it() -> None:
    step = chat_step(PreparedPlanning)
    assert step is not None
    saved = SavedSession(run_id="run-draft", stage_id=step.id, session_id="sess-1")

    prepared, runner, _ = await _prepare({"prepared-planning": PreparedPlanning}, _spec(saved=saved))

    assert prepared
    assert [name for name, _ in runner.calls] == [PREPARE_CHAT, RESTORE_SESSION, PREPARE_AGENT, DISCARD_PREPARED]
    assert runner.calls[2][1].resume_session_id == "sess-1"


@pytest.mark.parametrize(
    ("usable", "ran", "resumed"),
    [({"claude-code", "codex"}, "codex", "sess-1"), ({"claude-code"}, "claude-code", None)],
    ids=["the draft's own", "the other alone"],
)
async def test_a_draft_on_one_of_several_harnesses_is_prepared_on_its_own_when_the_machine_has_it(
    usable: set[str], ran: str, resumed: str | None
) -> None:
    saved = SavedSession(run_id="run-draft", stage_id="plan", session_id="sess-1", harness="codex")
    _, runner, _ = await _prepare({"prepared-either": PreparedEither}, _spec("prepared-either", saved), usable)

    (agent,) = [spec for name, spec in runner.calls if name == PREPARE_AGENT]
    assert (agent.harness.name, agent.resume_session_id) == (ran, resumed)


async def test_a_workflow_with_no_chat_in_a_light_workspace_prepares_nothing() -> None:
    prepared, runner, _ = await _prepare({"planning": Planning}, _spec("planning"))

    assert not prepared
    assert runner.calls == []
