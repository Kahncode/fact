"""The framework's `follow_ups` step files each human action a run's agents answered as a human task of its own."""

from fact.core.activity_contract import REPORT_STATUS
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.follow_ups import OpenTask, OpenTasks
from fact.core.types import RunResult, StepResult
from follow_ups_env import Filer
from lifecycle_workflows import LeavesFollowUps, LeavesFollowUpsThenFails
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import ISSUE, REPO, issue_run_input
from temporal_env import time_skipping_env
from temporalio.exceptions import ApplicationError

TASK_KEY = f"gh:{REPO}#{ISSUE}"
HUMAN_KEY = "gh:acme/widget#8"
ACTIONS = [
    {"title": "Turn on GitHub Pages", "body": "Open **Settings > Pages**, set Source to GitHub Actions."},
    {"title": "Add the secret", "body": "Add `WIDGET_TOKEN` under **Settings > Secrets**."},
    {"title": "Label it", "body": "Typed.", "labels": ["type:chore"]},  # refused
]
FOLLOW_UP = {"title": "refactor(sdk): the proper fix", "body": "Replace `x()`."}
OPEN = OpenTasks(tasks=[OpenTask(key=HUMAN_KEY, title="Turn on Pages for the widget", state="human")])


async def _run(filer: Filer, status: str = "done", **fake: object) -> tuple[RunResult, FakeActivities]:
    answer = {"status": status, "summary": "done", "follow_ups": [FOLLOW_UP], "human_actions": ACTIONS}
    fakes = FakeActivities(implement_script=[StepResult(outcome=StepOutcome.PASSED, outputs=answer)], **fake)
    env = await time_skipping_env()
    async with workers(env.client, fakes, LeavesFollowUps, real=[filer.file_follow_ups]):
        result = await env.client.execute_workflow(
            LeavesFollowUps.run, issue_run_input(), id="run-humans", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
    return result, fakes


async def test_a_run_with_nothing_to_change_files_each_human_action_blocked_by_its_task() -> None:
    filer = Filer()

    result, fakes = await _run(filer, status="nothing_to_do")

    [spec] = filer.calls
    assert spec.proposal is not None
    idea, *humans = spec.proposal.create
    assert idea.idea  # the follow-ups' one idea, beside the human tasks
    assert [(h.ref, h.title, h.human, h.depends_on) for h in humans] == [
        ("human-1", "Turn on GitHub Pages", True, [TASK_KEY]),
        ("human-2", "Add the secret", True, [TASK_KEY]),
    ]
    assert humans[0].body.endswith("\n\nOpen **Settings > Pages**, set Source to GitHub Actions.")
    assert [r.split(" (")[0] for r in spec.rejected_actions] == ["Label it"]
    assert result.outcome == RunOutcome.NOTHING_TO_DO  # its task closes as completed: the human tasks are then due
    [tasks] = result.outputs
    assert set(tasks.data["created"]) == {"follow-ups", "human-1", "human-2"}
    assert fakes.of(REPORT_STATUS)[-1].event == "nothing_to_do"


async def test_an_action_an_open_human_task_covers_is_not_filed() -> None:
    decisions = [
        {"follow_up": 1, "decision": "new", "key": "", "text": "", "why": ""},
        {"follow_up": 2, "decision": "covered", "key": HUMAN_KEY, "text": "", "why": "#8 asks for it."},
        {"follow_up": 3, "decision": "new", "key": "", "text": "", "why": ""},
    ]
    dedupe = StepResult(outcome=StepOutcome.PASSED, summary="decided", outputs={"decisions": decisions})
    filer = Filer()

    await _run(filer, open_tasks=OPEN, dedupe=dedupe)

    [spec] = filer.calls
    assert spec.proposal is not None
    assert [t.title for t in spec.proposal.create if t.human] == ["Add the secret"]
    assert [(c.title, c.key) for c in spec.covered_actions] == [("Turn on GitHub Pages", HUMAN_KEY)]


async def test_a_failed_dedupe_session_files_every_action_with_a_warning() -> None:
    filer = Filer()

    await _run(filer, open_tasks=OPEN, dedupe=ApplicationError("the session crashed", non_retryable=True))

    [spec] = filer.calls
    assert spec.proposal is not None
    assert [t.ref for t in spec.proposal.create if t.human] == ["human-1", "human-2"]
    assert spec.dedupe_warning is not None
    assert "the dedupe session failed" in spec.dedupe_warning


async def test_a_failed_run_files_its_human_actions_waiting_for_its_task() -> None:
    answer = {"status": "done", "summary": "designed", "human_actions": ACTIONS[:1]}
    failed = StepResult(outcome=StepOutcome.FAILED_ERROR, summary="broke")
    script = [StepResult(outcome=StepOutcome.PASSED, outputs=answer), failed, failed]
    fakes = FakeActivities(implement_script=script)
    filer = Filer()
    env = await time_skipping_env()
    async with workers(env.client, fakes, LeavesFollowUpsThenFails, real=[filer.file_follow_ups]):
        result = await env.client.execute_workflow(
            LeavesFollowUpsThenFails.run,
            issue_run_input(),
            id="run-humans-fails",
            task_queue=WORKFLOW_QUEUE,
            result_type=RunResult,
        )

    assert result.outcome == RunOutcome.FAILED
    [spec] = filer.calls
    assert spec.proposal is not None
    [human] = spec.proposal.create  # no follow-up: no idea
    assert (human.human, human.depends_on) == (True, [TASK_KEY])
