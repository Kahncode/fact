"""The handoff note: rendered, saved by `write_handoff` through the API, and read back into the task block by `agent_step`."""

from pathlib import Path

import pytest
from agent_env import FakeHarness
from fact.core.activity_inputs import HandoffInput, HandoffStep
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.models import Run
from fact.core.settings import Settings
from fact.core.types import PRRef, Task, WorkspaceHandle
from fact.sdk import claude_code
from fact.worker.activities.agent import AgentActivities, AgentStepInput
from fact.worker.activities.handoff import HandoffActivities
from fact.worker.handoff import HANDOFF_HEADING, render_handoff
from fact.worker.prompts import task_block
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from fastapi import FastAPI
from httpx import AsyncClient
from temporalio.testing import ActivityEnvironment

TASK = Task(key="gh:acme/widget#299", id="M2-99", title="Stop me", body="Do it")
PR = PRRef(repo="acme/widget", number=7, url="https://github.com/acme/widget/pull/7", head_sha="abc")
REPO = "acme/widget"


def _note(run_id: str = "run-0", **extra: object) -> HandoffInput:
    values: dict[str, object] = {
        "run_id": run_id,
        "task": TASK,
        "summary": "newer prompts",
        "stage_id": "wait_for_review",
        "attempt": 1,
        "steps": [
            HandoffStep(stage_id="implement", attempt=1, outcome=StepOutcome.PASSED, summary="Built the widget."),
            HandoffStep(stage_id="review", attempt=1, outcome=StepOutcome.PASSED, summary="Two findings."),
        ],
        "prs": [PR],
        "pushed": {REPO: "pushed-sha"},
    }
    return HandoffInput.model_validate(values | extra)


def test_note_holds_stage_summaries_and_prs() -> None:
    text = render_handoff(_note())
    assert text.startswith(
        f"{HANDOFF_HEADING}, which was stopped\n\nA previous run of {TASK.key} (`run-0`) was stopped:"
    )
    assert "was stopped: newer prompts\n" in text
    assert "build on the work that is good" in text
    assert "- Last stage reached: `wait_for_review` (attempt 1)" in text
    assert PR.url in text
    assert "- Last pushed in acme/widget: `pushed-sha`" in text
    assert "### implement (attempt 1): passed\n\nBuilt the widget." in text
    assert "### review (attempt 1): passed\n\nTwo findings." in text


@pytest.mark.parametrize(
    ("outcome", "ended"),
    [
        (RunOutcome.NEEDS_HUMAN, "ended needs_human"),
        (RunOutcome.FAILED, "failed"),
        (RunOutcome.NOTHING_TO_DO, "ended nothing_to_do"),
        (RunOutcome.SUCCEEDED, "succeeded"),
    ],
)
def test_note_names_how_the_run_ended_and_why(outcome: RunOutcome, ended: str) -> None:
    lines = render_handoff(_note(outcome=outcome, summary="the branch was taken over")).splitlines()
    assert lines[0] == f"{HANDOFF_HEADING}, which {ended}"
    assert lines[2] == f"A previous run of {TASK.key} (`run-0`) {ended}: the branch was taken over"


def test_note_names_a_wip_commit_as_unfinished_work() -> None:
    text = render_handoff(_note(pushed={REPO: "wip-sha", "acme/other": "done-sha"}, wip={REPO: "wip-sha"}))
    assert "- Last pushed in acme/widget: `wip-sha` (a WIP commit" in text
    assert "- Last pushed in acme/other: `done-sha`\n" in text
    assert "Its last commit (`wip-sha` in acme/widget) is WIP" in text
    assert "WIP" not in render_handoff(_note())


def test_note_of_a_run_stopped_before_any_step() -> None:
    text = render_handoff(_note(summary="", stage_id=None, attempt=None, steps=[], prs=[]))
    assert "was stopped: no reason given" in text
    assert "had not started a step" in text
    assert "It ran no agent session." in text
    assert "PRs" not in text


@pytest.fixture
def workspace(tmp_path: Path, run_id: str) -> WorkspaceHandle:
    prompts = tmp_path / "ws" / "widget" / ".fact" / "prompts"
    prompts.mkdir(parents=True)
    (prompts / "implement.md").write_text("Implement it.", encoding="utf-8")
    return WorkspaceHandle(
        run_id=run_id, root=str(tmp_path / "ws"), task_queue="sandbox", repos={REPO: str(prompts.parents[1])}
    )


def _agent(client: AsyncClient, tmp_path: Path, harness: FakeHarness) -> AgentActivities:
    reporter = StepReporter("http://test", client, log_dir=tmp_path / "logs")
    harness.folder = tmp_path
    pool = {"CLAUDE_CODE_OAUTH_TOKEN": "a-test-token-value"}
    return AgentActivities(
        reporter, LocalRunner(Settings()), secrets=lambda: pool, command=harness.command, follow_interval=0.02
    )


def _input(workspace: WorkspaceHandle, handoff_run_id: str | None) -> AgentStepInput:
    return AgentStepInput(
        run_id=workspace.run_id,
        stage_id="implement",
        attempt=1,
        handle=workspace,
        task=TASK,
        prompt_name="implement",
        harness=claude_code(),
        handoff_run_id=handoff_run_id,
    )


async def test_the_note_reaches_the_implement_prompt(
    app: FastAPI, client: AsyncClient, tmp_path: Path, workspace: WorkspaceHandle
) -> None:
    async with app.state.sessions() as session, session.begin():  # the last run
        run = Run(id="run-0", workflow_id="wf-0", project_id=1, task_key=TASK.key, workflow_type="standard")
        session.add(run)
    await ActivityEnvironment().run(HandoffActivities("http://test", client).write_handoff, _note())
    assert not app.state.artifacts.exists("runs/run-0/handoff.md")  # on its row, never a file
    harness = FakeHarness()
    await ActivityEnvironment().run(_agent(client, tmp_path, harness).agent_step, _input(workspace, "run-0"))
    (request,) = harness.requests
    block, prompt = request.prompt.split("\n---\n\n")  # the note ends the task block, ahead of the prompt
    assert HANDOFF_HEADING in block
    assert "Built the widget." in block
    assert prompt == "Implement it."


async def test_no_note_or_a_missing_one_leaves_handoff_empty(
    client: AsyncClient, tmp_path: Path, workspace: WorkspaceHandle
) -> None:
    harness = FakeHarness()
    agent = _agent(client, tmp_path, harness)
    await ActivityEnvironment().run(agent.agent_step, _input(workspace, None))
    await ActivityEnvironment().run(agent.agent_step, _input(workspace, "gone").model_copy(update={"attempt": 2}))
    assert [r.prompt for r in harness.requests] == [task_block(TASK) + "Implement it."] * 2
    log = (tmp_path / "logs" / workspace.run_id / "implement" / "2" / "output.log").read_text(encoding="utf-8")
    assert "handoff note of run gone: unavailable, left out" in log
