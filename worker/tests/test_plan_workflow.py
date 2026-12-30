"""
fact's stock `plan` workflow (`.fact/workflows/plan.py`): a light workspace, work-branch checkpoints, one Commit plan.

The proposal is stored after every turn and edit; nothing lands or reaches the tracker before the commit, which lands
the spec first, through a PR from the work branch checked from GitHub's list of its files, waited on and squash-merged,
then writes the tasks, and is retried by committing again after a failure.
"""

from datetime import UTC, datetime

import pytest
from fact.core.activity_contract import CHECKPOINT, PREPARE_WORKSPACE, PUSH_BRANCH, RECORD_STEP_OUTCOME, SHELL_STEP
from fact.core.conversation import AuthorType
from fact.core.enums import OutputType, RunOutcome
from fact.core.gates import SessionActionType
from fact.core.plan_inputs import LandPlanResult, OpenPlanPRResult
from fact.core.started_tasks import STARTED_TASK_ERROR, StartedRun, StartedTasks
from gate_harness import until_status
from plan_env import PR, PROPOSAL, PUSHED, Plan, Planner, _act, _proposals, _start, _waiting
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import BRANCH, REPO, issue_run_input, run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio.client import WorkflowUpdateFailedError
from temporalio.exceptions import ApplicationError

EDITED = {**PROPOSAL, "create": [{"ref": "api", "title": "feat(api): the widget route, edited", "ready": True}]}
OUTSIDE = "the plan changes files outside the planning paths (docs/**), nothing was merged: acme/widget: core/app.py"


def _assert_replies_are_the_answers(planner: Planner, turns: list[dict]) -> None:
    """Each turn's recorded reply is its answer's `reply`, which the turn's schema requires, as `output` and the rest."""
    replies = [m.body for m in planner.messages if m.author_type == AuthorType.AGENT]
    assert replies == [t["reply"] for t in turns]
    schema = planner.turns[0].output_schema or {}
    assert "reply" in schema["properties"]
    assert "reply" in schema["required"]


async def test_plan_stores_its_proposal_and_writes_nothing_before_a_commit_that_lands_then_writes_the_tasks() -> None:
    turns = [
        {"reply": "Which storage?", "plan_complete": False},
        {"reply": "Proposed.", "output": PROPOSAL, "plan_complete": True},
        {"reply": "Still complete?", "plan_complete": False},
        {"reply": "Complete.", "plan_complete": True},
    ]
    planner, fakes = (
        Planner(
            turns,
            [PUSHED, PUSHED, LandPlanResult()],  # the third commit: the spec merged already, nothing to push
            1,
            [OpenPlanPRResult(pr=PR, outside=["core/app.py"], problem=OUTSIDE)],
        ),
        FakeActivities(),
    )
    real = planner.real()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=real):
        handle = await _start(env, run_input(), "run-plan")
        try:
            await _waiting(handle, 1)
            with pytest.raises(WorkflowUpdateFailedError):  # no proposal, no plan complete
                await _act(handle, SessionActionType.COMMIT)
            await _act(handle, SessionActionType.SEND, "Postgres")
            complete = await _waiting(handle, 2)
            assert (complete.plan_complete, complete.can_commit, complete.can_apply) == (True, True, False)
            for refused in (SessionActionType.APPLY, SessionActionType.FINISH):  # a planning session only commits
                with pytest.raises(WorkflowUpdateFailedError):
                    await _act(handle, refused)
            await _act(handle, SessionActionType.EDIT, output=EDITED)
            edited = EDITED["create"][0]["title"]
            await until_status(
                handle, lambda s: s.session is not None and edited in str(s.session.output), idle=True, timer=True
            )
            await _act(handle, SessionActionType.SEND, "Anything else?")
            cleared = await _waiting(handle, 3)
            assert (cleared.plan_complete, cleared.can_commit) == (False, False)
            with pytest.raises(WorkflowUpdateFailedError):  # the message cleared it
                await _act(handle, SessionActionType.COMMIT)
            assert (planner.order, planner.applied) == ([], [])  # nothing landed or written before a commit
            await _act(handle, SessionActionType.SEND, "Finish it")
            await _waiting(handle, 4)
            for problem in ("core/app.py", "GitHub is down"):  # outside the paths; then landed, the tracker fails
                await _act(handle, SessionActionType.COMMIT)
                assert problem in ((await _waiting(handle, 4)).commit_error or "")
            await _act(handle, SessionActionType.COMMIT)  # retried: lands nothing new, writes the tasks
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED
    tasks = [o.data for o in result.outputs if o.output_type == OutputType.TASKS]
    assert tasks == [{"created": {"api": "gh:acme/widget#9"}, "edited": [], "closed": []}]
    # outside the paths: nothing merged; then merged, the tracker fails; retried: nothing to land, writes the tasks
    assert planner.order == ["land", "open_pr", "land", "open_pr", "merge", "apply", "land", "apply"]
    assert [spec.attempt for spec in planner.landed] == [1, 2, 3]
    assert planner.applied[-1].proposal.create[0].title == EDITED["create"][0]["title"]  # the edit is what commits
    assert planner.applied[-1].task_key == run_input().task.key
    stored = [[t["title"] for t in p["create"]] for p in _proposals(fakes)]
    titles = [PROPOSAL["create"][0]["title"], EDITED["create"][0]["title"]]
    assert stored == [titles[:1], titles[1:]]  # after each turn and edit that changed it; unchanged, nothing sent
    said = [m.body for m in planner.messages if m.author_type == AuthorType.FACT]
    assert any("core/app.py" in body for body in said)
    assert any("GitHub is down" in body for body in said)
    assert any(body.startswith("Committed the plan") and "gh:acme/widget#9" in body for body in said)
    assert len(fakes.of(PREPARE_WORKSPACE)) == 1
    assert not [s for s in fakes.of(SHELL_STEP) if s.check == "setup"]  # light: no setup
    assert all(c.planning for c in fakes.of(CHECKPOINT))  # one per turn, to the work branch


async def test_commit_plan_merges_a_pr_from_the_work_branch_and_never_pushes_the_default_branch() -> None:
    title = "docs(spec): widgets live in Postgres"  # the planner's, the PR's and the squashed commit's
    turns = [{"reply": "Proposed.", "output": {**PROPOSAL, "commit_title": title}, "plan_complete": True}]
    planner, fakes = Planner(turns, []), FakeActivities()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=planner.real()):
        handle = await _start(env, run_input(), "run-plan-pr")
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.COMMIT)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED
    _assert_replies_are_the_answers(planner, turns)  # committed: plan_complete and output came from the answer
    assert planner.order == ["land", "open_pr", "merge", "apply"]  # checked and merged before the tasks
    (opened,) = planner.opened
    assert (opened.repo, opened.branch, opened.head_sha) == (REPO, BRANCH, "work1")  # the work branch fact pushed
    assert opened.title == title
    assert opened.planning_paths == run_input().planning_paths
    (merged,) = planner.merged
    assert (merged.pr, merged.branch, merged.title) == (PR, BRANCH, title)
    assert not fakes.of(PUSH_BRANCH)  # no push but the work branch's, by `land_plan`


async def test_a_commit_conflict_sends_the_agent_a_turn_to_resolve_it() -> None:
    turns = [
        {"reply": "Proposed.", "output": PROPOSAL, "plan_complete": True},
        {"reply": "Resolved the merge.", "plan_complete": True},
    ]
    conflict = LandPlanResult(conflict={"acme/widget": ["docs/spec.md"]}, problem="the merge stopped: docs/spec.md")
    planner, fakes = Planner(turns, [conflict]), FakeActivities()
    real = planner.real()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=real):
        handle = await _start(env, run_input(), "run-plan-conflict")
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.COMMIT)
            await _waiting(handle, 2)
            await _act(handle, SessionActionType.COMMIT)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert "docs/spec.md" in planner.turns[1].context
    assert planner.order == ["land", "land", "open_pr", "merge", "apply"]


async def test_a_commit_that_would_leave_its_tracker_task_an_idea_is_refused() -> None:
    turns = [{"reply": "Proposed.", "output": PROPOSAL, "plan_complete": True}]
    planner, fakes = Planner(turns, []), FakeActivities()
    real = planner.real()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=real):
        handle = await _start(env, issue_run_input(), "run-plan-idea")
        try:
            opened = await _waiting(handle, 1)
            assert opened.can_commit is False
            with pytest.raises(WorkflowUpdateFailedError) as refused:
                await _act(handle, SessionActionType.COMMIT)
            assert "does not say what becomes of gh:acme/widget#5" in str(refused.value.cause)
        finally:
            await terminate_if_running(handle)

    assert planner.order == []


SUBJECT, STARTED = "gh:acme/widget#5", "gh:acme/widget#6"
ON_ISSUE = {
    **PROPOSAL,
    "subject": "updated",
    "edit": [{"key": SUBJECT, "ready": True}, {"key": STARTED, "title": "feat(api): the widget route, renamed"}],
}


async def test_a_commit_editing_a_started_task_lands_nothing_and_one_started_meanwhile_writes_nothing() -> None:
    turns = [{"reply": "Proposed.", "output": ON_ISSUE, "plan_complete": True}]
    planner, fakes = Planner(turns, [PUSHED, LandPlanResult()]), FakeActivities()
    url = "https://fact.test/projects/acme/runs/impl-1"
    run = StartedRun(
        task_key=STARTED, run_id="impl-1", url=url, open=False, created_at=datetime(2026, 1, 1, tzinfo=UTC)
    )
    planner.started = [StartedTasks(runs=[run])]  # the first commit's check; then no task is started, until Apply's
    planner.apply_errors = [ApplicationError(f"{STARTED} has started", type=STARTED_TASK_ERROR, non_retryable=True)]
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=planner.real()):
        handle = await _start(env, issue_run_input(), "run-plan-started")
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.COMMIT)
            refused = (await _waiting(handle, 1)).commit_error or ""
            assert planner.order == []  # nothing landed
            assert STARTED in refused
            assert run.url in refused  # named with the run that started it
            await _act(handle, SessionActionType.COMMIT)  # the task started while the spec landed
            assert "the spec landed, but no task was written" in ((await _waiting(handle, 1)).commit_error or "")
            removed = {**ON_ISSUE, "edit": ON_ISSUE["edit"][:1]}
            await _act(handle, SessionActionType.EDIT, output=removed)
            await until_status(handle, lambda s: s.session is not None and STARTED not in str(s.session.output))
            await _act(handle, SessionActionType.COMMIT)  # the edit removed: the rest is written
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert planner.order == ["land", "open_pr", "merge", "apply", "land", "apply"]
    assert [spec.keys for spec in planner.read_started] == [[SUBJECT, STARTED], [SUBJECT, STARTED], [SUBJECT]]
    assert [edit.key for edit in planner.applied[-1].proposal.edit] == [SUBJECT]


async def test_a_plan_that_only_closes_tasks_is_committed_once_no_run_is_on_them_and_names_them() -> None:
    closes = [{"key": STARTED, "action": "drop", "reason": "Repeats the widget route."}]
    turns = [{"reply": "Proposed.", "output": {"close": closes}, "plan_complete": True}]
    planner, fakes = Planner(turns, [LandPlanResult()]), FakeActivities()
    at = datetime(2026, 1, 1, tzinfo=UTC)
    gated = StartedRun(task_key=STARTED, run_id="impl-1", open=True, waiting=True, created_at=at)
    planner.started = [StartedTasks(runs=[gated])]  # the first commit's check; then its run ended
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=planner.real()):
        handle = await _start(env, run_input(), "run-plan-closes")
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.COMMIT)
            assert STARTED in ((await _waiting(handle, 1)).commit_error or "")
            assert planner.order == []  # nothing landed
            await _act(handle, SessionActionType.COMMIT)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert planner.order == ["land", "apply"]
    assert [spec.closes for spec in planner.read_started] == [[STARTED], [STARTED]]
    assert planner.applied[0].author == "Ada"  # who committed
    [tasks] = [o.data for o in result.outputs if o.output_type == OutputType.TASKS]
    assert tasks == {"created": {}, "edited": [], "closed": [STARTED]}
    assert fakes.of(RECORD_STEP_OUTCOME)[-1].outputs["tasks"]["closed"] == [STARTED]
    committed = [m.body for m in planner.messages if m.body.startswith("Committed the plan")]
    assert STARTED in committed[0]


async def test_committing_again_after_a_write_failed_halfway_ignores_a_run_its_own_writes_started() -> None:
    own = {**PROPOSAL, "subject": "updated", "edit": [{"key": SUBJECT, "ready": True}]}
    turns = [{"reply": "Proposed.", "output": own, "plan_complete": True}]
    planner, fakes = Planner(turns, [PUSHED, LandPlanResult()]), FakeActivities()
    planner.apply_failures = 1  # the write fails after marking the session's task ready, which the scheduler starts
    since = datetime(2100, 1, 1, tzinfo=UTC)  # long after the commit began writing
    planner.started = [
        StartedTasks(),
        StartedTasks(runs=[StartedRun(task_key=SUBJECT, run_id="impl-1", open=True, created_at=since)]),
    ]
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=planner.real()):
        handle = await _start(env, issue_run_input(), "run-plan-own-start")
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.COMMIT)
            assert "the tasks were not written" in ((await _waiting(handle, 1)).commit_error or "")
            await _act(handle, SessionActionType.COMMIT)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert [spec.keys for spec in planner.read_started] == [[SUBJECT], [SUBJECT]]
    first, second = planner.applied
    assert first.writing_since is not None
    assert second.writing_since == first.writing_since  # the time the commit first began writing, kept


async def test_a_continued_session_starts_from_its_stored_proposal() -> None:
    planner, fakes = (
        Planner([{"reply": "Where were we? Your proposal stands.", "plan_complete": True}], []),
        FakeActivities(),
    )
    real = planner.real()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=real):
        handle = await _start(env, run_input().model_copy(update={"proposal": PROPOSAL}), "run-plan-continued")
        try:
            opened = await _waiting(handle, 1)
            assert opened.output is not None
            assert opened.output["create"][0]["title"] == PROPOSAL["create"][0]["title"]
            assert opened.can_commit  # the opening turn said complete, the stored proposal is the one to commit
        finally:
            await terminate_if_running(handle)

    opening = planner.turns[0].instructions_context or ""  # Claude Code takes the context as its instructions
    assert "Your proposal from the last session" in opening
    assert PROPOSAL["create"][0]["title"] in opening  # the opening turn reads it
    assert [p["create"][0]["title"] for p in _proposals(fakes)] == [PROPOSAL["create"][0]["title"]]  # stored again


async def test_a_session_on_a_worked_task_is_told_the_branch_it_reads() -> None:
    planner, fakes = Planner([{"reply": "Read the run's code.", "plan_complete": False}], []), FakeActivities()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=planner.real()):
        handle = await _start(env, run_input().model_copy(update={"task_branch": "fact/gh-12"}), "run-plan-worked")
        try:
            await _waiting(handle, 1)
        finally:
            await terminate_if_running(handle)

    opening = planner.turns[0].instructions_context or ""
    assert "`origin/fact/gh-12`" in opening  # where the run's code is, to read; its note is in the task block
