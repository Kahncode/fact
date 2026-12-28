"""`Standard` passes its harness and step limits to every step, and resumes a session its limit paused."""

from datetime import timedelta

from fact.core.activity_contract import AGENT_STEP, CHECKPOINT, SHELL_STEP
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.step_defaults import AgentStepDefaults, ShellStepDefaults, StepDefaultsConfig
from fact.core.step_limits import LIMIT_OUTPUT, LimitReached
from fact.core.types import StageSettings, StepResult
from fact.sdk.step_defaults import SDK_STEP_DEFAULTS
from standard_env import load_workflow_module
from standard_fakes import FakeActivities
from standard_harness import run_standard
from standard_inputs import run_input
from temporalio.client import WorkflowHistory

MAX_TURNS = 7
SHELL_MINUTES = 5
AGENT_MINUTES = 20
MARGIN = timedelta(minutes=5)


def _timeouts(history: WorkflowHistory, name: str) -> set[timedelta]:
    """Return Temporal's `start_to_close_timeout` of every activity `name` the run scheduled."""
    scheduled = [
        e.activity_task_scheduled_event_attributes
        for e in history.events
        if e.HasField("activity_task_scheduled_event_attributes")
    ]
    return {a.start_to_close_timeout.ToTimedelta() for a in scheduled if a.activity_type.name == name}


def _limited(limit: LimitReached) -> StepResult:
    return StepResult(
        outcome=StepOutcome.STOPPED_BY_MONITOR,
        summary=limit.note,
        outputs={LIMIT_OUTPUT: limit.model_dump()},
        session_id="s-1",
    )


async def test_steps_get_the_workflows_harness_and_the_projects_limits() -> None:
    stages = {"review": StageSettings(prompt="review")}
    limits = StepDefaultsConfig(
        agent=AgentStepDefaults(max_turns=MAX_TURNS, timeout_minutes=AGENT_MINUTES, max_continuations=1),
        shell=ShellStepDefaults(timeout_minutes=SHELL_MINUTES),
    )
    fakes = FakeActivities()
    run = run_input().model_copy(update={"stages": stages, "step_defaults": limits})
    _, history = await run_standard(fakes, "run-limits", run)
    agents = fakes.of(AGENT_STEP)
    assert agents
    sdk = SDK_STEP_DEFAULTS.agent
    harness = load_workflow_module("_harnesses").OPUS
    assert all(a.harness == harness for a in agents)  # its class's chooser's, through each activity's payload
    assert {(a.max_turns, a.permission_mode) for a in agents} == {(MAX_TURNS, sdk.permission_mode)}
    assert {(a.timeout_s, a.max_continuations) for a in agents} == {(AGENT_MINUTES * 60, 1)}
    # the worker enforces the limits; Temporal's own timeout is a margin past them
    assert _timeouts(history, AGENT_STEP) == {timedelta(minutes=AGENT_MINUTES) + MARGIN}
    assert _timeouts(history, SHELL_STEP) == {timedelta(minutes=SHELL_MINUTES) + MARGIN}
    assert {s.timeout_s for s in fakes.of(SHELL_STEP)} == {SHELL_MINUTES * 60}


async def test_a_paused_session_is_committed_and_resumed_as_often_as_its_step_says() -> None:
    paused = [
        _limited(LimitReached(value="60 min", resumes=True, note="reached its 60 min limit, resumed (2 of 4)")),
        _limited(LimitReached(value="300 turns", resumes=True, note="reached its 300 turn limit, resumed (3 of 4)")),
    ]
    fakes = FakeActivities(implement_script=list(paused))
    result, _ = await run_standard(fakes, "run-paused")

    assert result.outcome == RunOutcome.SUCCEEDED  # no failure: nothing for the task's failure cap to count
    first, second, third = [s for s in fakes.of(AGENT_STEP) if s.stage_id == "implement"]
    assert (first.resume_session_id, second.resume_session_id, third.resume_session_id) == (None, "s-1", "s-1")
    assert "60 min" in second.context
    assert "committed" in second.context
    assert [s.limits_reached for s in (first, second, third)] == [[], ["60 min"], ["60 min", "300 turns"]]
    order = [name for name, spec in fakes.calls if name in {AGENT_STEP, CHECKPOINT}]
    assert order[:5] == [AGENT_STEP, CHECKPOINT, AGENT_STEP, CHECKPOINT, AGENT_STEP]
    assert fakes.of(CHECKPOINT)[0].wip == "wip: implement #1 ended stopped_by_monitor, uncommitted work"


async def test_a_session_the_guard_stopped_ends_the_run_with_its_reason_and_no_retry() -> None:
    ended = _limited(LimitReached(value="60 min", note="the last 60 min changed nothing"))
    fakes = FakeActivities(implement_script=[ended])
    result, _ = await run_standard(fakes, "run-guarded")

    assert result.outcome == RunOutcome.FAILED
    assert "the last 60 min changed nothing" in result.summary
    assert len(fakes.of(AGENT_STEP)) == 1
