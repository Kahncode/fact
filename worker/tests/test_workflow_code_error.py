"""An error a workflow's code raises: its run ends naming the file and line, its pool paused, instead of retrying it."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from fact.core.activity_contract import NOTIFY, PAUSE_MISCONFIGURED_POOL, RECORD_RUN_FINISHED, RECORD_RUN_SLOT
from fact.core.activity_inputs import MisconfiguredPoolInput
from fact.core.enums import RunEndCause, RunOutcome
from fact.core.run_end import RunEnd
from fact.core.types import RunResult
from fact.sdk.base import FactWorkflow
from fact.sdk.workflow_errors import run_steps
from fact.worker.bases import COMBINED_DIR
from fact.worker.error_reports import fact_bug, report_workflow_errors
from fact.worker.workflow_imports import load_workflows
from sentry_stub import reporting
from standard_env import RUNNER_QUEUE, WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import run_standard, workers
from standard_inputs import run_input
from temporal_env import time_skipping_env
from temporalio import activity
from temporalio.exceptions import ApplicationError
from temporalio.workflow import NondeterminismError

FILE = ".fact/workflows/gone.py"
MACHINE = RUNNER_QUEUE.removeprefix("runner-local-")
# a gate's `level` and a step's are no arguments of the SDK: the first is raised in the file, the second inside the SDK
WORKFLOW = """
from fact.sdk import Agent, Workflow, workflow


@workflow("gone")
class Gone(Workflow):
    implement = Agent("Implement")

    async def steps(self) -> None:
        await self.implement()
        await {call}
"""
LINE = 11
GATE = 'self.gate("approve", {"summary": "Ship it"}, level=2)'
STEP = "self.implement(level=2)"


def _load(name: str, checkout: Path, call: str = GATE) -> type[FactWorkflow]:
    """Import the workflow from `checkout`'s `.fact/`, as a worker loading `name`'s version does."""
    file = checkout / FILE
    file.parent.mkdir(parents=True)
    file.write_text(WORKFLOW.replace("{call}", call), encoding="utf-8")
    (loaded,) = load_workflows(name, checkout, "c" * 40)
    return loaded


@pytest.mark.parametrize("call", [GATE, STEP], ids=["gate", "step"])
async def test_a_removed_sdk_argument_ends_the_run_and_pauses_its_pool_naming_the_file_and_line(
    tmp_path: Path, call: str
) -> None:
    fakes = FakeActivities()
    name = f"gone-{call[5:9]}"

    result, _ = await run_standard(fakes, name, workflow_cls=_load(name, tmp_path, call))

    assert result.outcome == RunOutcome.FAILED
    assert f"{FILE}, line {LINE}: TypeError: " in result.summary
    assert "'level'" in result.summary
    (pause,) = fakes.of(PAUSE_MISCONFIGURED_POOL)
    assert (pause.file, pause.line, pause.stage_id, pause.machine) == (FILE, LINE, "implement", MACHINE)
    assert pause.reason in result.summary
    (finished,) = fakes.of(RECORD_RUN_FINISHED)
    assert finished.end == RunEnd(stage="implement", attempt=1, cause=RunEndCause.CODE_ERROR)
    assert not fakes.of(NOTIFY)  # the paused pool's problem is the one notification
    assert not [s for s in fakes.of(RECORD_RUN_SLOT) if s.ask]  # it ended: no wait for the pool


async def test_a_run_ends_only_once_its_pool_is_paused(tmp_path: Path) -> None:
    """Ended uncounted with its pool open, its task would start again at once, for ever."""
    tried: list[MisconfiguredPoolInput] = []

    @activity.defn(name=PAUSE_MISCONFIGURED_POOL)
    async def refused_first(spec: MisconfiguredPoolInput) -> None:
        tried.append(spec)
        if len(tried) == 1:
            msg = "the API refused it"
            raise ApplicationError(msg, non_retryable=True)

    fakes, cls = FakeActivities(), _load("gone-later", tmp_path)
    env = await time_skipping_env()
    async with workers(env.client, fakes, cls, real=[refused_first]):
        result = await env.client.execute_workflow(
            "gone", run_input(), id="gone-later", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )

    assert result.outcome == RunOutcome.FAILED
    assert len(tried) == 2  # noqa: PLR2004 - refused, then written
    assert [s.ask for s in fakes.of(RECORD_RUN_SLOT)] == [False]  # it kept no slot meanwhile


@pytest.mark.parametrize(("own", "reported"), [(False, 1), (True, 0)], ids=["stock", "own"])
async def test_an_error_of_a_stock_file_also_goes_to_facts_error_reports(
    tmp_path: Path, *, own: bool, reported: int
) -> None:
    clone = tmp_path / "clone"
    (clone / ".fact" / "workflows").mkdir(parents=True)
    (clone / ".fact" / "project.yaml").write_text("extends: stock\n", encoding="utf-8")
    if own:  # the project's file replaces the stock's at its path
        (clone / FILE).write_text("", encoding="utf-8")
    name = f"gone-stock-{reported}"
    cls = _load(name, clone / ".git" / COMBINED_DIR / "v1")
    fakes = FakeActivities()

    with reporting(keep=fact_bug) as sent:
        report_workflow_errors()
        result, _ = await run_standard(fakes, name, workflow_cls=cls)

    assert result.outcome == RunOutcome.FAILED
    assert [p.file for p in fakes.of(PAUSE_MISCONFIGURED_POOL)] == [FILE]  # the project's problem either way
    assert [e["tags"]["workflow"] for e in sent.events] == ["gone"] * reported


async def test_temporals_own_errors_keep_their_handling() -> None:
    async def steps() -> None:
        msg = "the history does not match"
        raise NondeterminismError(msg)

    with pytest.raises(NondeterminismError):
        await run_steps(SimpleNamespace(workflow=SimpleNamespace(fact_steps=steps)))  # type: ignore[arg-type]
