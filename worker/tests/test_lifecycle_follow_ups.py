"""The framework's `follow_ups` step: what a run's agents left for later, filed once at its end as one idea."""

import asyncio

import pytest
from fact.core.activity_contract import (
    AGENT_STEP,
    FILE_FOLLOW_UPS,
    READ_OPEN_TASKS,
    REPORT_STATUS,
    AgentStepInput,
    FileFollowUpsInput,
    FileFollowUpsResult,
)
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.follow_ups import OpenTask, OpenTasks
from fact.core.types import RunResult, StepResult
from gate_harness import POLL_S, WAIT_S
from lifecycle_workflows import LeavesFollowUps, LeavesFollowUpsThenFails, LeavesFollowUpsThenStops
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import finished, workers
from standard_inputs import RUN_URL, run_input
from temporal_env import time_skipping_env
from temporalio import activity
from temporalio.client import WorkflowFailureError
from temporalio.exceptions import ApplicationError

FOLLOW_UPS = [
    {"title": "refactor(sdk): the proper fix", "body": "Replace `x()`."},
    {"title": "Ship it now", "body": "Start at once.", "status": "planned"},  # refused, never downgraded
    {"title": "Label it", "body": "Typed.", "labels": ["type:chore"]},  # refused too
    *({"title": f"Idea {i}", "body": f"Maybe {i}."} for i in range(1, 3)),
    {"title": "refactor(sdk):  the PROPER fix", "body": "Again."},  # the same title: kept once
]


class Filer:
    """`file_follow_ups`: records each call, creates a key per task, or fails with `fail`."""

    def __init__(self, fail: Exception | None = None) -> None:
        self.calls: list[FileFollowUpsInput] = []
        self.fail = fail

    @activity.defn(name=FILE_FOLLOW_UPS)
    async def file_follow_ups(self, spec: FileFollowUpsInput) -> FileFollowUpsResult:
        self.calls.append(spec)
        if self.fail is not None:
            raise self.fail
        tasks = spec.proposal.create if spec.proposal is not None else []
        created = {t.ref: f"gh:acme/widget#{i}" for i, t in enumerate(tasks)}
        return FileFollowUpsResult(created=created, appended=list(dict.fromkeys(a.key for a in spec.appends)))


class SecondSessionWorks(FakeActivities):
    """The first implement session leaves follow-ups; the next one runs until it is canceled."""

    def __init__(self, answer: dict[str, object]) -> None:
        super().__init__(implement_script=[StepResult(outcome=StepOutcome.PASSED, outputs=answer)])
        self.working = asyncio.Event()

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        if self.implement_script:
            return await super().agent_step(spec)
        self._call(AGENT_STEP, spec)
        self.working.set()
        while True:
            activity.heartbeat()
            await asyncio.sleep(POLL_S)


async def _run(
    filer: Filer, follow_ups: list[dict[str, object]] = FOLLOW_UPS, **fake: object
) -> tuple[RunResult, FakeActivities]:
    answer = {"status": "done", "summary": "done", "follow_ups": follow_ups}
    fakes = FakeActivities(implement_script=[StepResult(outcome=StepOutcome.PASSED, outputs=answer)], **fake)
    env = await time_skipping_env()
    async with workers(env.client, fakes, LeavesFollowUps, real=[filer.file_follow_ups]):
        result = await env.client.execute_workflow(
            LeavesFollowUps.run, run_input(), id="run-follow-ups", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
    return result, fakes


async def test_a_run_that_only_left_follow_ups_files_them_as_one_idea_and_succeeds() -> None:
    filer = Filer()

    result, fakes = await _run(filer)

    assert result.outcome == RunOutcome.SUCCEEDED  # its follow-ups are its `tasks` output
    *_, ended = fakes.of(REPORT_STATUS)  # its work is done: the task closes, naming what it filed
    assert (ended.event, ended.detail) == ("completed", "gh:acme/widget#0")
    [tasks] = result.outputs
    assert tasks.data["created"] == {"follow-ups": "gh:acme/widget#0"}
    [spec] = filer.calls  # once per run
    assert spec.proposal is not None
    [idea] = spec.proposal.create
    assert (idea.idea, idea.ready, idea.labels) == (True, False, [])
    assert idea.title.startswith("Follow-ups from ")
    assert RUN_URL in idea.body
    sections = idea.body.split("\n\n## ")[1:]
    assert sections == ["refactor(sdk): the proper fix\n\nReplace `x()`.", "Idea 1\n\nMaybe 1.", "Idea 2\n\nMaybe 2."]
    assert [r.split(" (")[0] for r in spec.rejected] == ["Ship it now", "Label it"]


async def test_a_run_that_left_no_follow_up_files_nothing() -> None:
    filer = Filer()

    result, fakes = await _run(filer, [])

    assert (result.outcome, result.outputs) == (RunOutcome.NOTHING_TO_DO, [])
    assert filer.calls == []
    assert fakes.of(READ_OPEN_TASKS) == []  # nothing to check: no dedupe session either
    assert [s.prompt_name for s in fakes.of(AGENT_STEP)] == ["implement"]


async def test_a_failure_to_file_leaves_the_outcome_as_it_was() -> None:
    result, fakes = await _run(Filer(fail=ApplicationError("GitHub is down", non_retryable=True)))

    assert (result.outcome, result.outputs) == (RunOutcome.NOTHING_TO_DO, [])
    assert fakes.of(REPORT_STATUS)[-1].event == "nothing_to_do"  # closes the task, naming nothing filed


@pytest.mark.parametrize(
    "failure",
    [
        StepResult(outcome=StepOutcome.FAILED_ERROR, summary="broke"),  # a step ends the run `failed`
        ApplicationError("the session crashed", non_retryable=True),  # a Temporal failure escapes `steps()`
    ],
    ids=["failed_step", "temporal_failure"],
)
async def test_a_failed_run_still_files_its_follow_ups(failure: StepResult | Exception) -> None:
    answer = {"status": "done", "summary": "designed", "follow_ups": FOLLOW_UPS[:1]}
    fails = [failure, failure]  # a `failed_error` session is tried once more
    fakes = FakeActivities(implement_script=[StepResult(outcome=StepOutcome.PASSED, outputs=answer), *fails])
    filer = Filer()
    env = await time_skipping_env()
    async with workers(env.client, fakes, LeavesFollowUpsThenFails, real=[filer.file_follow_ups]):
        handle = await env.client.start_workflow(
            LeavesFollowUpsThenFails.run,
            run_input(),
            id=f"run-fails-{type(failure).__name__}",
            task_queue=WORKFLOW_QUEUE,
            result_type=RunResult,
        )
        if isinstance(failure, Exception):
            with pytest.raises(WorkflowFailureError):
                await handle.result()
        else:
            assert (await handle.result()).outcome == RunOutcome.FAILED

    [spec] = filer.calls
    assert spec.proposal is not None
    [idea] = spec.proposal.create
    assert "## refactor(sdk): the proper fix" in idea.body
    assert finished(fakes) == RunOutcome.FAILED


async def test_a_person_stopping_the_run_files_none_of_its_follow_ups() -> None:
    fakes = SecondSessionWorks({"status": "done", "summary": "designed", "follow_ups": FOLLOW_UPS[:1]})
    filer = Filer()
    env = await time_skipping_env()
    async with workers(env.client, fakes, LeavesFollowUpsThenFails, real=[filer.file_follow_ups]):
        handle = await env.client.start_workflow(
            LeavesFollowUpsThenFails.run,
            run_input(),
            id="run-stopped",
            task_queue=WORKFLOW_QUEUE,
            result_type=RunResult,
        )
        async with asyncio.timeout(WAIT_S):
            await fakes.working.wait()  # the second session runs: the first left its follow-ups
        await handle.cancel(reason="not now")
        result = await handle.result()

    assert result.outcome == RunOutcome.STOPPED
    assert filer.calls == []
    assert finished(fakes) == RunOutcome.STOPPED


async def test_a_run_whose_steps_end_it_stopped_files_none_of_its_follow_ups() -> None:
    answer = {"status": "done", "summary": "designed", "follow_ups": FOLLOW_UPS[:1]}
    fakes = FakeActivities(implement_script=[StepResult(outcome=StepOutcome.PASSED, outputs=answer)])
    filer = Filer()
    env = await time_skipping_env()
    async with workers(env.client, fakes, LeavesFollowUpsThenStops, real=[filer.file_follow_ups]):
        result = await env.client.execute_workflow(
            LeavesFollowUpsThenStops.run,
            run_input(),
            id="run-ends-stopped",
            task_queue=WORKFLOW_QUEUE,
            result_type=RunResult,
        )

    assert result.outcome == RunOutcome.STOPPED
    assert filer.calls == []
    assert finished(fakes) == RunOutcome.STOPPED


IDEA_KEY = "gh:acme/widget#5"
OPEN = OpenTasks(
    tasks=[
        OpenTask(key=IDEA_KEY, title="Split the module", state="idea"),
        OpenTask(key="gh:acme/widget#6", title="Fix the formatter", state="ready"),
    ]
)
THREE = [{"title": f"Idea {i}", "body": f"Maybe {i}."} for i in range(1, 4)]


def _decided(*decisions: dict[str, object]) -> StepResult:
    return StepResult(outcome=StepOutcome.PASSED, summary="decided", outputs={"decisions": list(decisions)})


async def test_follow_ups_all_added_to_open_ideas_end_the_run_succeeded_as_edited() -> None:
    adds = [
        {"follow_up": n, "decision": "adds_to", "key": IDEA_KEY, "text": f"More {n}.", "why": ""} for n in (1, 2, 3)
    ]
    filer = Filer()

    result, fakes = await _run(filer, THREE, open_tasks=OPEN, dedupe=_decided(*adds))

    [dedupe] = [s for s in fakes.of(AGENT_STEP) if s.prompt_name == "dedupe_follow_ups"]
    assert dedupe.stage_id == "follow_ups"
    assert "Fix the formatter" in dedupe.context
    [spec] = filer.calls
    assert spec.proposal is None  # nothing new: no idea filed
    assert [a.marker for a in spec.appends] == [f"<!-- fact:follow-up run-1/{n} -->" for n in (1, 2, 3)]
    assert spec.dedupe_warning is None
    assert result.outcome == RunOutcome.SUCCEEDED
    [tasks] = result.outputs
    assert tasks.data == {"created": {}, "edited": [IDEA_KEY]}
    *_, ended = fakes.of(REPORT_STATUS)
    assert (ended.event, ended.detail) == ("completed", IDEA_KEY)


async def test_follow_ups_all_covered_file_nothing() -> None:
    covered = [
        {"follow_up": n, "decision": "covered", "key": "gh:acme/widget#6", "text": "", "why": "#6 does it."}
        for n in (1, 2, 3)
    ]
    filer = Filer()

    result, _ = await _run(filer, THREE, open_tasks=OPEN, dedupe=_decided(*covered))

    [spec] = filer.calls
    assert (spec.proposal, spec.appends) == (None, [])
    assert [(c.title, c.key) for c in spec.covered] == [(f"Idea {i}", "gh:acme/widget#6") for i in (1, 2, 3)]
    assert (result.outcome, result.outputs) == (RunOutcome.NOTHING_TO_DO, [])


async def test_a_failed_dedupe_session_files_every_follow_up_as_new_with_a_warning() -> None:
    filer = Filer()
    crash = ApplicationError("the session crashed", non_retryable=True)

    result, _ = await _run(filer, THREE, open_tasks=OPEN, dedupe=crash)

    [spec] = filer.calls
    assert spec.proposal is not None
    assert [s.split("\n")[0] for s in spec.proposal.create[0].body.split("\n\n## ")[1:]] == [
        "Idea 1",
        "Idea 2",
        "Idea 3",
    ]
    assert spec.appends == []
    assert spec.dedupe_warning is not None
    assert "the dedupe session failed" in spec.dedupe_warning
    assert result.outcome == RunOutcome.SUCCEEDED
