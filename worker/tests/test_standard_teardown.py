"""
`Standard` on the local runner and a bare remote: CI keeps the workspace, a review wait or a question tears it down.

The rework after changes requested commits on top of the pushed branch, in a fresh clone; a question's uncommitted
edits are pushed as a `wip:` commit and found again by the resumed session.
"""

import subprocess
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fact.core.activity_contract import AGENT_STEP, SHELL_STEP, WAIT_FOR_ANSWER, WAIT_FOR_CI
from fact.core.change_set_inputs import CIPoll, WaitForCIInput
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.review_inputs import Comment, ReviewEvent, WaitForAnswerInput, WaitForReviewInput
from fact.core.settings import Settings
from fact.core.step_inputs import AgentStepInput
from fact.core.types import RunResult, StepResult
from fact.worker.activities.push import PushActivities
from fact.worker.activities.workspace import WorkspaceActivities
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from standard_env import RUNNER_QUEUE, WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import STANDARD, workers
from standard_inputs import BRANCH, REPO, issue_run_input, run_input
from standard_question_fakes import answer, blocked
from standard_variants import Reviewed
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity

COMMENT = Comment(
    id=55, comment_type="review_comment", author="octo", body="Rename", created_at=datetime(2026, 11, 27, tzinfo=UTC)
)
IMPLEMENT = StepResult(
    outcome=StepOutcome.PASSED,
    outputs={"status": "done", "decision": "implement", "replies": [], "instructions": "rename it"},
)


def _git(*args: str, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)  # noqa: S603, S607
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@pytest.fixture
def remote(tmp_path: Path) -> Path:
    bare, seed = tmp_path / "widget.git", tmp_path / "seed"
    _git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    _git("clone", str(bare), str(seed), cwd=tmp_path)
    (seed / "README.md").write_text("widget\n", encoding="utf-8")
    _git("add", ".", cwd=seed)
    _git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-m", "init", cwd=seed)
    _git("push", "origin", "HEAD:main", cwd=seed)
    return bare


@dataclass
class Committing(FakeActivities):
    """Each `implement` session commits a file in the real clone; the waits note whether the clone is there."""

    workspace: Path = Path()
    seen: list[tuple[str, bool]] = field(default_factory=list)  # (wait, its workspace exists)

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        if spec.prompt_name == "implement":
            clone = Path(spec.handle.repos[REPO])
            done = [s for s in self.of(AGENT_STEP) if s.prompt_name == "implement"]
            name = f"change-{len(done) + 1}.txt"
            (clone / name).write_text("done\n", encoding="utf-8")
            _git("add", name, cwd=clone)
            _git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-m", f"add {name}", cwd=clone)
        return await FakeActivities.agent_step(self, spec)

    @activity.defn(name=WAIT_FOR_CI)
    async def wait_for_ci(self, spec: WaitForCIInput) -> CIPoll:
        self.seen.append((WAIT_FOR_CI, self.workspace.exists()))
        return await FakeActivities.wait_for_ci(self, spec)

    @activity.defn(name="wait_for_review")
    async def wait_for_review(self, spec: WaitForReviewInput) -> list[ReviewEvent]:
        self.seen.append(("wait_for_review", self.workspace.exists()))
        return await FakeActivities.wait_for_review(self, spec)


async def test_review_tears_the_workspace_down_and_the_rework_commits_on_the_pushed_branch_in_a_fresh_one(
    settings: Settings, client: httpx.AsyncClient, remote: Path
) -> None:
    runner = LocalRunner(settings, remote_url=lambda _: remote.as_uri(), task_queue=RUNNER_QUEUE)
    reporter = StepReporter("http://test", client, log_dir=settings.data_dir / "logs")
    workspace = WorkspaceActivities(runner, reporter)
    real = [
        workspace.prepare_workspace,
        workspace.teardown_workspace,
        PushActivities(runner, None, reporter).checkpoint,
    ]
    fakes = Committing(review_script=["changes_requested", "merged"], comments=[COMMENT], review_reply=[IMPLEMENT])
    fakes.workspace = settings.workspaces_dir / "run-1"
    env = await time_skipping_env()
    async with workers(env.client, fakes, Reviewed, real):
        handle = await env.client.start_workflow(
            Reviewed.run, run_input(), id="run-teardown", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED
    waits = [(wait, exists) for wait, exists in fakes.seen if wait != WAIT_FOR_CI]
    assert {exists for wait, exists in fakes.seen if wait == WAIT_FOR_CI} == {True}  # CI keeps the workspace
    assert waits == [("wait_for_review", False), ("wait_for_review", False)]  # every review wait holds none
    assert [s.check for s in fakes.of(SHELL_STEP) if s.check == "setup"] == ["setup", "setup"]  # a fresh one, set up
    log = _git("log", "--format=%s", BRANCH, cwd=remote).splitlines()
    assert log == ["add change-2.txt", "add change-1.txt", "init"]  # the rework on top of what was pushed


@dataclass
class Asking(FakeActivities):
    """`implement` edits a file without committing it and asks; resumed, it notes whether its fresh clone has it."""

    workspace: Path = Path()
    seen: list[tuple[str, bool]] = field(default_factory=list)  # (what, whether it was there)

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        if spec.prompt_name == "implement":
            draft = Path(spec.handle.repos[REPO]) / "draft.txt"
            if spec.resume_session_id is None:
                draft.write_text("half done\n", encoding="utf-8")
            else:
                self.seen.append(("draft", draft.read_text(encoding="utf-8") == "half done\n"))
        return await FakeActivities.agent_step(self, spec)

    @activity.defn(name=WAIT_FOR_ANSWER)
    async def wait_for_answer(self, spec: WaitForAnswerInput) -> list[Comment]:
        self.seen.append((WAIT_FOR_ANSWER, self.workspace.exists()))
        return await FakeActivities.wait_for_answer(self, spec)


async def test_a_question_with_uncommitted_edits_pushes_them_and_the_resumed_session_finds_them(
    settings: Settings, client: httpx.AsyncClient, remote: Path
) -> None:
    runner = LocalRunner(settings, remote_url=lambda _: remote.as_uri(), task_queue=RUNNER_QUEUE)
    reporter = StepReporter("http://test", client, log_dir=settings.data_dir / "logs")
    workspace = WorkspaceActivities(runner, reporter)
    real = [
        workspace.prepare_workspace,
        workspace.teardown_workspace,
        PushActivities(runner, None, reporter).checkpoint,
    ]
    mention = COMMENT.model_copy(update={"comment_type": "comment", "body": "@sofact-dev v2"})
    fakes = Asking(
        implement_script=[blocked("v1 or v2?")],
        issue_answers=[[mention]],
        comments=[mention],
        answers=[answer("continue", instructions="v2")],
        gate_decisions=None,
    )
    fakes.workspace = settings.workspaces_dir / "run-1"
    env = await time_skipping_env()
    async with workers(env.client, fakes, STANDARD, real):
        handle = await env.client.start_workflow(
            STANDARD.run, issue_run_input(), id="run-ask-edits", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert fakes.seen == [(WAIT_FOR_ANSWER, False), ("draft", True)]  # no workspace while waiting; the edit is back
    branch = issue_run_input().repos[0].branch
    log = _git("log", "--format=%s", branch, cwd=remote).splitlines()
    assert "wip: implement #1 before a wait, uncommitted work" in log
