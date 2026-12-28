"""What the models a `Script` step calls used: its `usage` events added up on its step, whatever its outcome."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest
from fact.core.enums import StepOutcome
from fact.core.settings import Settings
from fact.core.step_inputs import ScriptStepInput
from fact.core.types import WorkspaceHandle
from fact.worker.activities.script import ScriptActivities
from fact.worker.reporting import StepReporter
from fact.worker.runners import ExecExit, LocalRunner
from fact.worker.runners.base import ExecOutput
from httpx import AsyncClient
from standard_inputs import run_input
from temporalio.testing import ActivityEnvironment

SMALL = {"model": "acme/small", "tokens_in": 100, "tokens_out": 10, "cache_read_tokens": 40, "cost_usd": 0.0004}
LARGE = {"model": "acme/large", "tokens_in": 1000, "cache_write_tokens": 300, "cost_usd": 0.25}
CALLS = [SMALL, LARGE, SMALL]
RECORDS = "import os, sys; open(os.environ['FACT_EVENTS'], 'w').write(sys.argv[1]); "


class EndingRunner(LocalRunner):
    """Runs a command to its end, then says it `ended` another way: killed at its timeout, or stopped by the run."""

    ended: ExecExit | asyncio.CancelledError | None = None

    async def exec(self, *args: Any, **options: Any) -> AsyncIterator[ExecOutput]:  # noqa: ANN401
        async for item in super().exec(*args, **options):
            if isinstance(item, ExecExit) and self.ended is not None:
                if isinstance(self.ended, asyncio.CancelledError):
                    raise self.ended
                yield self.ended
            else:
                yield item


@pytest.fixture
def runner(settings: Settings) -> EndingRunner:
    return EndingRunner(settings)


@pytest.fixture
def scripts(runner: EndingRunner, client: AsyncClient, tmp_path: Path) -> ScriptActivities:
    return ScriptActivities(runner, StepReporter("http://test", client, log_dir=tmp_path / "logs"))


@pytest.fixture
def spec(run_id: str, tmp_path: Path) -> Callable[..., ScriptStepInput]:
    """Return how to describe a step whose script records `calls`, then runs `then`."""

    def make(calls: list[dict[str, Any]], then: str = "") -> ScriptStepInput:
        events = "".join(json.dumps({"usage": call}) + "\n" for call in calls)
        return ScriptStepInput(
            run_id=run_id,
            stage_id="judge",
            attempt=1,
            project="acme",
            task=run_input(run_id).task,
            argv=["python", "-c", RECORDS + then, events],
            handle=WorkspaceHandle(run_id=run_id, root=str(tmp_path), task_queue="sandbox"),
            wants_result=False,
        )

    return make


async def _run(client: AsyncClient, run_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return the run and its one step, as the API gives them."""
    run = (await client.get(f"/api/v1/runs/{run_id}")).json()
    (step,) = run["steps"]
    return run, step


def _used(step: dict[str, Any]) -> tuple[Any, ...]:
    tokens = tuple(step[f] for f in ("tokens_in", "tokens_out", "cache_read_tokens", "cache_write_tokens"))
    return step["served_model"], *tokens, None if step["cost_usd"] is None else float(step["cost_usd"])


ADDED_UP = ("acme/small", 1200, 20, 80, 300, 0.2508)


@pytest.mark.parametrize(
    ("then", "ended", "outcome"),
    [
        ("", None, StepOutcome.PASSED),
        ("sys.exit(1)", None, StepOutcome.FAILED_ERROR),
        ("", ExecExit(exit_code=-1, timed_out=True), StepOutcome.FAILED_ERROR),
    ],
    ids=["passed", "failed", "timed-out"],
)
async def test_the_calls_are_added_up_on_the_step_and_in_its_run(  # noqa: PLR0913, PLR0917 - the cases and fixtures
    runner: EndingRunner,
    scripts: ScriptActivities,
    client: AsyncClient,
    run_id: str,
    spec: Callable[..., ScriptStepInput],
    then: str,
    ended: ExecExit | None,
    outcome: StepOutcome,
) -> None:
    runner.ended = ended

    result = await ActivityEnvironment().run(scripts.script_step, spec(CALLS, then))

    run, step = await _run(client, run_id)
    assert (result.outcome, _used(step)) == (outcome, ADDED_UP)
    assert (float(run["cost_usd"]), run["cost_unknown_steps"]) == (0.2508, 0)


async def test_a_stopped_script_keeps_what_its_calls_used(
    runner: EndingRunner,
    scripts: ScriptActivities,
    client: AsyncClient,
    run_id: str,
    spec: Callable[..., ScriptStepInput],
) -> None:
    runner.ended = asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await ActivityEnvironment().run(scripts.script_step, spec(CALLS))

    assert _used((await _run(client, run_id))[1]) == ADDED_UP


async def test_one_call_without_a_cost_makes_the_steps_unknown(
    scripts: ScriptActivities, client: AsyncClient, run_id: str, spec: Callable[..., ScriptStepInput]
) -> None:
    await ActivityEnvironment().run(scripts.script_step, spec([SMALL, {"model": "acme/large", "tokens_in": 1000}]))

    run, step = await _run(client, run_id)
    assert _used(step) == ("acme/large", 1100, 10, 40, 0, None)  # the latest model on a tie
    assert run["cost_unknown_steps"] == 1


@pytest.mark.parametrize(
    "wrong",
    [
        {"model": "acme/small"},
        {"tokens_in": 1},
        {**SMALL, "tokens_out": -1},
        {**SMALL, "cost_usd": -0.1},
        {**SMALL, "cost": 0.1},
    ],
    ids=["no-tokens", "no-model", "negative-tokens", "negative-cost", "misspelled"],
)
async def test_a_malformed_call_fails_the_step_naming_its_line(
    scripts: ScriptActivities, spec: Callable[..., ScriptStepInput], wrong: dict[str, Any]
) -> None:
    result = await ActivityEnvironment().run(scripts.script_step, spec([SMALL, wrong]))

    assert result.outcome == StepOutcome.FAILED_ERROR
    assert result.summary.startswith("FACT_EVENTS line 2: ")
