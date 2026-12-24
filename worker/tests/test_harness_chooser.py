"""A session's harness chosen from what its machine has (`fact.sdk.run_machine`): when it is asked, and what a resume does."""

from collections.abc import Callable, Mapping
from typing import Any

import pytest
from fact.core.activity_contract import (
    AGENT_STEP,
    HAS_SECRET,
    PAUSE_MISCONFIGURED_POOL,
    PREPARE_WORKSPACE,
    READ_POOL_HOLD,
)
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.harness_protocol import SESSION_END_OUTPUT
from fact.core.pool_pause import RunHold
from fact.core.settings import Settings
from fact.core.step_inputs import HasSecretInput
from fact.core.types import RunResult, StepResult
from fact.worker.activities.machine import MachineActivities
from fact.worker.runners import LocalRunner
from lifecycle_workflows import AsksTooEarly, ChoosesItsHarness
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import STANDARD, workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity

HOLDS_IT = True
HOLD = RunHold(pool="acme/local", paused_until=None, detail="paused until resumed")
LIMITED = StepResult(
    outcome=StepOutcome.FAILED_ERROR,
    summary="the usage limit refused the session",
    session_id="s-1",
    outputs={SESSION_END_OUTPUT: "rate_limited"},
)


class Machines:
    """`has_secret`, answered by each machine the run is on in turn, the last for good; its calls join the fakes'."""

    def __init__(self, fakes: FakeActivities, *answers: bool) -> None:
        self._fakes, self._answers = fakes, list(answers)

    @activity.defn(name=HAS_SECRET)
    async def has_secret(self, spec: HasSecretInput) -> bool:
        self._fakes.calls.append((HAS_SECRET, spec))
        return self._answers.pop(0) if len(self._answers) > 1 else self._answers[0]


async def _run(fakes: FakeActivities, workflow_cls: type, *real: Callable[..., Any], run_id: str) -> RunResult:
    env = await time_skipping_env()
    async with workers(env.client, fakes, workflow_cls, real=real):
        fakes.client = env.client
        handle = await env.client.start_workflow(
            workflow_cls.run, run_input(), id=run_id, task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            return await handle.result()
        finally:
            await terminate_if_running(handle)


async def test_a_chooser_is_asked_after_the_pool_hold_on_the_machine_and_its_answer_runs_the_session() -> None:
    fakes = FakeActivities(pool_holds=[HOLD])  # held, then on whichever machine takes the run
    await _run(fakes, ChoosesItsHarness, Machines(fakes, HOLDS_IT).has_secret, run_id="run-chooses")

    order = [n for n, _ in fakes.calls if n in {READ_POOL_HOLD, PREPARE_WORKSPACE, HAS_SECRET, AGENT_STEP}]
    assert order[order.index(READ_POOL_HOLD) :] == [READ_POOL_HOLD, PREPARE_WORKSPACE, HAS_SECRET, AGENT_STEP]
    (session,) = fakes.of(AGENT_STEP)
    assert session.harness.name == "codex"


@pytest.mark.parametrize(
    ("machines", "ran", "resumed"),
    [((False, False), "claude-code", "s-1"), ((False, True), "codex", None)],
    ids=["the same harness", "another harness"],
)
async def test_a_wait_onto_another_machine_resumes_the_session_only_on_the_harness_that_ran_it(
    machines: tuple[bool, ...], ran: str, resumed: str | None
) -> None:
    fakes = FakeActivities(implement_script=[LIMITED])
    await _run(fakes, ChoosesItsHarness, Machines(fakes, *machines).has_secret, run_id=f"run-moves-{ran}")

    first, second = fakes.of(AGENT_STEP)
    assert (first.harness.name, second.harness.name, second.resume_session_id) == ("claude-code", ran, resumed)
    assert (second.context == first.context) == (resumed is None)  # another harness starts the step over


async def test_a_run_holding_no_workspace_is_refused_an_answer() -> None:
    fakes = FakeActivities()
    result = await _run(fakes, AsksTooEarly, Machines(fakes, HOLDS_IT).has_secret, run_id="run-too-early")

    assert result.outcome == RunOutcome.FAILED
    assert "holds no workspace" in (result.summary or "")
    assert fakes.of(HAS_SECRET) == []
    assert len(fakes.of(PAUSE_MISCONFIGURED_POOL)) == 1  # an error of the workflow's code


@pytest.mark.parametrize(
    ("held", "harness"),
    [
        ({"CODEX_API_KEY": "k"}, "codex"),
        ({"CODEX_API_KEY": "k", "CLAUDE_CODE_OAUTH_TOKEN": "t"}, "claude-code"),
    ],
)
async def test_the_standard_workflow_runs_on_what_the_machine_can_sign_in_with(
    held: Mapping[str, str], harness: str, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("fact.worker.activities.machine.shutil.which", lambda name: name)  # every CLI is installed
    fakes = FakeActivities()
    machine = MachineActivities(LocalRunner(settings), lambda: held)
    result = await _run(fakes, STANDARD, machine.can_use_harness, run_id=f"run-standard-{harness}")

    assert result.outcome == RunOutcome.SUCCEEDED
    assert {s.harness.name for s in fakes.of(AGENT_STEP)} == {harness}
