"""The factory's `onboard` workflow (`factory/.fact/workflows/onboard.py`, a new project's setup) on fake activities."""

import importlib
import sys

from fact.core.activity_contract import (
    AGENT_STEP,
    CHECKPOINT,
    NOTIFY,
    OPEN_CHANGE_SET,
    RECORD_MESSAGE,
    RECORD_OUTPUT,
    REPORT_STATUS,
    SCRIPT_STEP,
    SEED_HOME,
)
from fact.core.conversation import RecordMessageInput
from fact.core.enums import ChangeSetState, RunOutcome, StepOutcome
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.gates import SEND_MESSAGE, SessionAction, SessionActionType, SessionState, SessionStatus
from fact.core.onboarding import ScaffoldResult, SeedHomeInput
from fact.core.run_output_keys import CHANGE_SET_KEY
from fact.core.settings import REPO_ROOT
from fact.core.step_inputs import AgentStepInput, ScriptStepInput
from fact.core.types import RunInput, RunResult, StepResult, Task
from gate_harness import until_status
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import REPO, run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from temporalio.client import WorkflowHandle

sys.path.insert(0, str(REPO_ROOT / "factory" / ".fact" / "workflows"))
Onboard = importlib.import_module("onboard").Onboard

PR_TEXT = {"title": "chore(fact): set up fact", "body": "`test`: `npm test`, from ci.yml."}


class Setup:
    """The setup's own activities: every turn answers `PR_TEXT`, every check passes; `done` lists what ran, in order."""

    def __init__(self) -> None:
        self.done: list[str] = []
        self.seeded: list[SeedHomeInput] = []
        self.scaffolds: list[ScriptStepInput] = []
        self.turns: list[AgentStepInput] = []

    @activity.defn(name=SEED_HOME)
    async def seed_home(self, spec: SeedHomeInput) -> None:
        self.done.append("seed")
        self.seeded.append(spec)

    @activity.defn(name=SCRIPT_STEP)
    async def script_step(self, spec: ScriptStepInput) -> StepResult:
        self.done.append(spec.stage_id)
        if spec.stage_id == "check":
            return StepResult(outcome=StepOutcome.PASSED, summary="passes")
        self.scaffolds.append(spec)
        result = ScaffoldResult(written=[".fact/project.yaml", ".fact/repo.yaml"])
        return StepResult(outcome=StepOutcome.PASSED, outputs={"result": result.model_dump(mode="json")})

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        self.done.append("turn")
        self.turns.append(spec)
        outputs = {"reply": "reply", "status": "done", "summary": "turn", "output": PR_TEXT}
        return StepResult(outcome=StepOutcome.PASSED, outputs=outputs, session_id="s-1")

    @activity.defn(name=RECORD_MESSAGE)
    async def record_message(self, spec: RecordMessageInput) -> None:
        """Record nothing: the conversation is the interactive step's own tests'."""

    @property
    def real(self) -> list:
        return [self.seed_home, self.script_step, self.agent_step, self.record_message]


def _input() -> RunInput:
    task = Task(key="fact:_factory/edit-1", id="edit-1", title="Set up widget", body="")
    choices = {"task_source": "internal", "project": "widget"}  # the project set up, stored with New project's choices
    update = {"project": FACTORY_PROJECT, "task": task, "home_repo": REPO}
    return run_input().model_copy(update={**update, "onboarding_choices": choices})


async def _waiting(handle: WorkflowHandle, turns: int) -> SessionStatus:
    def ready(status: object) -> bool:
        session = getattr(status, "session", None)
        if session is None or session.saving:  # the last turn's checkpoint and check still run
            return False
        return session.state == SessionState.WAITING and session.turns == turns

    status = await until_status(handle, ready, idle=True, timer=True)
    assert status.session is not None
    return status.session


async def test_a_setup_shows_the_config_takes_changes_then_opens_the_pr_and_ends() -> None:
    setup, fakes = Setup(), FakeActivities()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Onboard, real=setup.real):
        handle = await env.client.start_workflow(
            Onboard.run, _input(), id="run-onboard", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            opened = await _waiting(handle, 1)
            change = SessionAction(action=SessionActionType.SEND, text="Run the e2e tests too", author="Ada")
            await handle.execute_update(SEND_MESSAGE, change)
            await _waiting(handle, 2)
            await handle.execute_update(SEND_MESSAGE, SessionAction(action=SessionActionType.COMMIT, author="Ada"))
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert setup.done == ["seed", "scaffold", "turn", "check", "turn", "check"]
    assert opened.can_commit  # the first reply is enough to open the PR
    assert setup.seeded[0].home == REPO
    (scaffold,) = setup.scaffolds
    assert (scaffold.input["project"], scaffold.input["home"]) == ("widget", REPO)
    assert scaffold.input["choices"] == {"task_source": "internal"}  # New project's
    opening = setup.turns[0]
    assert opening.prompt_name == "onboard"
    assert "Project `widget`" in (opening.instructions_context or "")
    turns = [c for c in fakes.of(CHECKPOINT) if c.allowed_paths]
    assert turns
    assert all(c.allowed_paths == [".fact/**"] for c in turns)
    assert result.outcome == RunOutcome.SUCCEEDED  # it waits for no merge, no runner
    assert fakes.of(OPEN_CHANGE_SET)[0].title == PR_TEXT["title"]
    change_set = [o.output for o in fakes.of(RECORD_OUTPUT) if o.output.key == CHANGE_SET_KEY]
    assert change_set[-1].state == ChangeSetState.OPEN
    assert {report.event for report in fakes.of(REPORT_STATUS)} == {"run_started"}  # nothing holds its task
    assert not fakes.of(NOTIFY)


async def test_a_message_on_the_open_pr_continues_on_its_branch_without_starting_over() -> None:
    setup = Setup()
    continued = _input().model_copy(update={"opening_context": "Continues this AI edit: Drop the lint step"})
    env = await time_skipping_env()
    async with workers(env.client, FakeActivities(), Onboard, real=setup.real):
        handle = await env.client.start_workflow(
            Onboard.run, continued, id="run-onboard-continued", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await _waiting(handle, 1)
        finally:
            await terminate_if_running(handle)

    assert setup.done == ["turn", "check"]
    assert "Drop the lint step" in (setup.turns[0].instructions_context or "")
