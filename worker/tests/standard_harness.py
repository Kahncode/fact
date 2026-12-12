"""Harness for the `Standard` workflow tests: fake activities registered under the real names, and a test server."""

from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from fact.core.activity_contract import (
    AGENT_STEP,
    CONTROL_QUEUE,
    FACT_DIR_CHANGED,
    NOTIFY,
    PREPARE_WORKSPACE,
    READ_OPEN_TASKS,
    RECORD_GATE_ANSWERED,
    RECORD_GATE_OPENED,
    RECORD_OUTPUT,
    RECORD_RUN_FINISHED,
    RECORD_RUN_SLOT,
    RECORD_RUN_STARTED,
    RECORD_STEP_INSTRUCTIONS,
    RECORD_STEP_OUTCOME,
    REPORT_STATUS,
    RESTORE_SESSION,
    SAVE_SESSION,
    SHELL_STEP,
    TEARDOWN_WORKSPACE,
    WORKSPACE_CHANGED,
    WRITE_HANDOFF,
)
from fact.core.activity_inputs import (
    GateAnsweredInput,
    GateOpenedInput,
    HandoffInput,
    NotifyInput,
    RecordOutputInput,
    ReportStatusInput,
    RunFinishedInput,
    RunSlotInput,
    RunStartedInput,
)
from fact.core.enums import StepOutcome
from fact.core.follow_ups import OpenTasks, OpenTasksInput
from fact.core.gates import GateDecision
from fact.core.git_inputs import FactDirChangedInput, WorkspaceChangedInput
from fact.core.session_inputs import SessionFileInput
from fact.core.step_inputs import AgentStepInput, ShellStepInput, StepInstructionsInput, StepOutcomeInput
from fact.core.types import BranchHead, RunInput, RunResult, StepResult, WorkspaceHandle, WorkspaceSpec
from fact.sdk.change_set_flow import MAX_BASE_SYNCS  # noqa: F401 - re-exported
from fact.sdk.experiments import ExperimentsInterceptor
from fact.sdk.review_wait import REVIEW_STAGE
from fact.worker.activity_workers import activity_name, by_zone
from fact.worker.loader import sandbox_runner
from gate_harness import answer
from standard_env import OPTIONS, PAST_CAP_QUEUE, POOL_QUEUE, RUNNER_QUEUE, WORKFLOW_QUEUE, load_standard
from standard_inputs import BRANCH, CLEAN_REVIEW, LEARNED, LOW_RISK, REPLY, run_input
from standard_pr_fakes import FakePRSteps
from standard_question_fakes import FakeQuestionSteps
from standard_results import agent_sessions, change_set_states, checks, finished  # noqa: F401 - re-exported
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from temporalio.client import Client, WorkflowHandle, WorkflowHistory
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Interceptor, Worker


@dataclass
class FakeActivities(FakePRSteps, FakeQuestionSteps):
    """Scripted step results. `test_failures` is how many `test` checks fail before one passes."""

    test_failures: int = 0
    implement_outcome: StepOutcome = StepOutcome.PASSED
    setup_outcome: StepOutcome = StepOutcome.PASSED
    implement_script: list[StepResult | Exception] = field(default_factory=list)  # first implement sessions, in order
    fix_checks_script: list[StepResult | Exception] = field(default_factory=list)  # first `fix_checks` sessions
    fix_ci_script: list[StepResult | Exception] = field(default_factory=list)  # first `fix_ci` sessions, in order
    review: StepResult = field(
        default_factory=lambda: StepResult(outcome=StepOutcome.PASSED, summary="looks good", outputs=CLEAN_REVIEW)
    )
    address_outcome: StepOutcome = StepOutcome.PASSED
    address_outputs: dict[str, Any] = field(default_factory=lambda: {"summary": "addressed"})
    learn: StepResult | Exception = field(
        default_factory=lambda: StepResult(outcome=StepOutcome.PASSED, outputs=LEARNED)
    )
    classify: StepResult = field(default_factory=lambda: StepResult(outcome=StepOutcome.PASSED, outputs=LOW_RISK))
    review_reply: list[StepResult] = field(default_factory=list)  # each `review_reply` session, in order
    test_failures_after_address: int = 0  # `test` failures once `address_review` has run
    checked_out: str = BRANCH  # the branch `prepare_workspace` reports, as when another workspace holds `BRANCH`
    behind_base: bool = False  # whether `prepare_workspace` reports the resumed branch behind its base
    remote_heads: list[str] = field(default_factory=list)  # the task branch's remote head at each prepare; then none
    fix_ci_outcome: StepOutcome = StepOutcome.PASSED
    resolve_outcome: StepOutcome = StepOutcome.PASSED  # how each `resolve_conflicts` session ends
    test_failures_after_resolve: int = 0  # `test` failures once a `resolve_conflicts` session has run
    # How `record_gate_opened` answers each gate, in order, then reject; None: the test answers them itself.
    # Answering inside the activity keeps the time-skipping server busy, so it never skips to the workflow's timeout.
    gate_decisions: list[GateDecision] | None = field(default_factory=list)
    client: Client | None = None  # set by `started_standard`, to answer gates
    workspaces: str = "/ws"  # where `prepare_workspace` puts the run's folder: a real one for activities that use it
    fact_changed: bool = False  # whether the change touches `.fact/` (`fact_dir_changed`), adding the `fact_check`
    changed: bool = True  # whether the run has a change (`workspace_changed`); False: a design run's empty diff
    slot_free: bool = True  # how `record_run_slot` answers a run asking for a slot; False: the test grants it
    sessions: dict[str, str] = field(default_factory=dict)  # the artifact store's saved sessions: key -> session id
    open_tasks: OpenTasks = field(default_factory=OpenTasks)  # what `read_open_tasks` answers; none: no dedupe session
    dedupe: StepResult | Exception | None = None  # how the `dedupe_follow_ups` session ends; None: a default pass

    @activity.defn(name=RECORD_RUN_STARTED)
    async def record_run_started(self, spec: RunStartedInput) -> None:
        self._call(RECORD_RUN_STARTED, spec)

    @activity.defn(name=RECORD_RUN_FINISHED)
    async def record_run_finished(self, spec: RunFinishedInput) -> None:
        self._call(RECORD_RUN_FINISHED, spec)

    @activity.defn(name=RECORD_OUTPUT)
    async def record_output(self, spec: RecordOutputInput) -> None:
        self._call(RECORD_OUTPUT, spec)

    @activity.defn(name=RECORD_STEP_OUTCOME)
    async def record_step_outcome(self, spec: StepOutcomeInput) -> None:
        self._call(RECORD_STEP_OUTCOME, spec)

    @activity.defn(name=RECORD_STEP_INSTRUCTIONS)
    async def record_step_instructions(self, spec: StepInstructionsInput) -> None:
        self._call(RECORD_STEP_INSTRUCTIONS, spec)

    @activity.defn(name=RECORD_RUN_SLOT)
    async def record_run_slot(self, spec: RunSlotInput) -> bool:
        self._call(RECORD_RUN_SLOT, spec)
        return spec.ask and self.slot_free

    @activity.defn(name=RECORD_GATE_OPENED)
    async def record_gate_opened(self, spec: GateOpenedInput) -> str:
        self._call(RECORD_GATE_OPENED, spec)
        if spec.stage == REVIEW_STAGE:  # GitHub answers it, through `wait_for_review`
            return f"step-{spec.gate_id}"
        if self.gate_decisions is not None and self.client is not None:
            decision = self.gate_decisions.pop(0) if self.gate_decisions else GateDecision.REJECT
            handle = self.client.get_workflow_handle(activity.info().workflow_id)
            await answer(handle, spec.gate_id, decision)
        return f"step-{spec.gate_id}"

    @activity.defn(name=RECORD_GATE_ANSWERED)
    async def record_gate_answered(self, spec: GateAnsweredInput) -> None:
        self._call(RECORD_GATE_ANSWERED, spec)

    @activity.defn(name=NOTIFY)
    async def notify(self, spec: NotifyInput) -> int:
        self._call(NOTIFY, spec)
        return len(self.of(NOTIFY))

    @activity.defn(name=REPORT_STATUS)
    async def report_status(self, spec: ReportStatusInput) -> None:
        self._call(REPORT_STATUS, spec)

    @activity.defn(name=WRITE_HANDOFF)
    async def write_handoff(self, spec: HandoffInput) -> str:
        self._call(WRITE_HANDOFF, spec)
        return f"runs/{spec.run_id}/handoff.md"

    @activity.defn(name=PREPARE_WORKSPACE)
    async def prepare_workspace(self, spec: WorkspaceSpec) -> WorkspaceHandle:
        self._call(PREPARE_WORKSPACE, spec)
        root = f"{self.workspaces}/{spec.run_id}"
        repos = {r.full_name: f"{root}/widget" for r in spec.repos}
        branches = dict.fromkeys(repos, self.checked_out)
        behind = list(repos) if self.behind_base else []
        sha = self.remote_heads.pop(0) if self.remote_heads and spec.repos else ""
        heads = {r.full_name: BranchHead(repo=r.full_name, branch=r.branch, sha=sha, author="octo") for r in spec.repos}
        return WorkspaceHandle(
            run_id=spec.run_id,
            root=root,
            task_queue=RUNNER_QUEUE,
            repos=repos,
            branches=branches,
            behind_base=behind,
            remote_heads=heads if sha else {},
        )

    @activity.defn(name=TEARDOWN_WORKSPACE)
    async def teardown_workspace(self, handle: WorkspaceHandle) -> None:
        self._call(TEARDOWN_WORKSPACE, handle)

    @activity.defn(name=SAVE_SESSION)
    async def save_session(self, spec: SessionFileInput) -> bool:
        self._call(SAVE_SESSION, spec)
        self.sessions[spec.key] = spec.session_id
        return True

    @activity.defn(name=RESTORE_SESSION)
    async def restore_session(self, spec: SessionFileInput) -> None:
        self._call(RESTORE_SESSION, spec)
        if self.sessions.get(spec.key) != spec.session_id:  # as the worker's: missing, a fallback's fails at once
            msg = f"no session file {spec.key}"
            raise ApplicationError(msg, non_retryable=True)

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        self._call(AGENT_STEP, spec)
        implementing = spec.prompt_name == "implement"
        script = {
            "implement": self.implement_script,
            "fix_checks": self.fix_checks_script,
            "fix_ci": self.fix_ci_script,
        }.get(spec.prompt_name)
        if script:
            scripted = script.pop(0)
            if isinstance(scripted, Exception):
                raise scripted
            return scripted
        if spec.prompt_name in {"review", "classify", "review_reply", "answer"}:
            return self._judge(spec.prompt_name)
        scripted_one = {"learn": self.learn, "dedupe_follow_ups": self.dedupe}.get(spec.prompt_name)
        if scripted_one is not None:
            if isinstance(scripted_one, Exception):
                raise scripted_one
            return scripted_one
        fixes = {"fix_ci": (self.fix_ci_outcome, "fixed CI"), "resolve_conflicts": (self.resolve_outcome, "resolved")}
        if spec.prompt_name == "resolve_conflicts":
            self.test_failures += self.test_failures_after_resolve
        if spec.prompt_name in fixes:
            outcome, summary = fixes[spec.prompt_name]
            return StepResult(outcome=outcome, summary=summary)
        if spec.prompt_name == "address_review":
            self.test_failures += self.test_failures_after_address
            return StepResult(outcome=self.address_outcome, summary="addressed", outputs=self.address_outputs)
        outputs = {"title": "feat(widget): add the widget"} if implementing else {}
        outcome = self.implement_outcome if implementing else StepOutcome.PASSED
        return StepResult(outcome=outcome, summary=f"{spec.prompt_name} done", outputs=outputs)

    def _judge(self, prompt: str) -> StepResult:
        """Answer the sessions that judge rather than change: the review, classify, review replies and answers."""
        if prompt == "answer":
            return self.next_answer()
        if prompt == "review_reply":
            return (
                self.review_reply.pop(0) if self.review_reply else StepResult(outcome=StepOutcome.PASSED, outputs=REPLY)
            )
        return self.review if prompt == "review" else self.classify

    @activity.defn(name=SHELL_STEP)
    async def shell_step(self, spec: ShellStepInput) -> StepResult:
        self._call(SHELL_STEP, spec)
        if spec.check == "setup":
            return StepResult(outcome=self.setup_outcome, summary="`uv sync` exited with 1")
        if spec.check == "test" and self.test_failures > 0:
            self.test_failures -= 1
            outputs = {"command": ["pytest"], "exit_code": 1, "failure_output": "FAILED test_widget"}
            return StepResult(outcome=StepOutcome.FAILED_CHECKS, summary="`pytest` exited with 1", outputs=outputs)
        return StepResult(outcome=StepOutcome.PASSED)

    @activity.defn(name=FACT_DIR_CHANGED)
    async def fact_dir_changed(self, spec: FactDirChangedInput) -> bool:
        self._call(FACT_DIR_CHANGED, spec)
        return self.fact_changed

    @activity.defn(name=WORKSPACE_CHANGED)
    async def workspace_changed(self, spec: WorkspaceChangedInput) -> bool:
        self._call(WORKSPACE_CHANGED, spec)
        return self.changed

    @activity.defn(name=READ_OPEN_TASKS)
    async def read_open_tasks(self, spec: OpenTasksInput) -> OpenTasks:
        self._call(READ_OPEN_TASKS, spec)
        return self.open_tasks

    def gates(self, name: str) -> list:
        """Return the calls of a gate activity for gates a person answers, without the review wait."""
        return [g for g in self.of(name) if g.stage != REVIEW_STAGE]


@asynccontextmanager
async def workers(  # noqa: PLR0913 - the workflow, its activities and how they run
    client: Client,
    fakes: FakeActivities,
    workflow_cls: type,
    real: Sequence[Callable[..., Any]] = (),
    *,
    cached: bool = True,
    control_interceptors: Sequence[Interceptor] = (),
) -> AsyncIterator[None]:
    """
    Run `workflow_cls` on the fakes, and on the `real` activities given instead of them.

    `control_interceptors`: around the control activities, as the worker runs them (`RunScopeInterceptor`).

    Without `cached`, the workflow worker keeps no run in memory: each workflow task replays the run's history, as a
    restarted worker does, and a test may stop it and start another between two tasks.
    """
    activities = [
        fakes.record_run_started,
        fakes.record_run_finished,
        fakes.record_output,
        fakes.record_step_outcome,
        fakes.record_step_instructions,
        fakes.record_run_slot,
        fakes.prepare_workspace,
        fakes.teardown_workspace,
        fakes.save_session,
        fakes.restore_session,
        fakes.push_branch,
        fakes.checkpoint,
        fakes.branch_heads,
        fakes.worktree_states,
        fakes.describe_change_set,
        fakes.open_change_set,
        fakes.post_cost_comment,
        fakes.wait_for_ci,
        fakes.write_ci_logs,
        fakes.wait_for_review,
        fakes.collect_comments,
        fakes.post_replies,
        fakes.post_comment,
        fakes.request_review,
        fakes.app_slug,
        fakes.wait_for_answer,
        fakes.merge_change_set,
        fakes.classify_signals,
        fakes.label_change_set,
        fakes.sync_base,
        fakes.record_gate_opened,
        fakes.record_gate_answered,
        fakes.notify,
        fakes.write_handoff,
        fakes.report_status,
        fakes.agent_step,
        fakes.shell_step,
        fakes.fact_dir_changed,
        fakes.workspace_changed,
        fakes.read_open_tasks,
    ]
    replaced = {activity_name(fn) for fn in real}
    activities = [fn for fn in activities if activity_name(fn) not in replaced] + list(real)
    zones = by_zone(activities)  # each fake on the queue of its spec's zone, as the worker registers the real ones
    async with AsyncExitStack() as stack:
        workflows = Worker(
            client,
            task_queue=WORKFLOW_QUEUE,
            workflows=[workflow_cls],
            workflow_runner=sandbox_runner(),
            interceptors=[ExperimentsInterceptor()],  # as the worker runs it
            **OPTIONS,
            **({} if cached else {"max_cached_workflows": 0}),
        )
        await stack.enter_async_context(workflows)
        control = Worker(
            client,
            task_queue=CONTROL_QUEUE,
            activities=zones["control"],
            interceptors=list(control_interceptors),
            **OPTIONS,
        )
        await stack.enter_async_context(control)
        workspace = Worker(client, task_queue=RUNNER_QUEUE, activities=zones["workspace"], **OPTIONS)
        await stack.enter_async_context(workspace)
        prepare = [fn for fn in zones["workspace"] if activity_name(fn) == PREPARE_WORKSPACE]
        await stack.enter_async_context(Worker(client, task_queue=POOL_QUEUE, activities=prepare, **OPTIONS))
        await stack.enter_async_context(Worker(client, task_queue=PAST_CAP_QUEUE, activities=prepare, **OPTIONS))
        yield


_standard = load_standard()
STANDARD = _standard.Standard
MAX_FIX_ATTEMPTS = _standard.MAX_FIX_ATTEMPTS


@asynccontextmanager
async def started_standard(
    fakes: FakeActivities, workflow_id: str, run: RunInput | None = None, workflow_cls: type = STANDARD
) -> AsyncIterator[tuple[WorkflowEnvironment, WorkflowHandle]]:
    """
    Start `Standard` (or `workflow_cls`, a variant) on a time-skipping server; the test drives it and awaits the result.
    """
    env = await time_skipping_env()
    async with workers(env.client, fakes, workflow_cls):
        fakes.client = env.client
        handle = await env.client.start_workflow(
            workflow_cls.run, run or run_input(), id=workflow_id, task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            yield env, handle
        finally:
            await terminate_if_running(handle)


async def run_standard(
    fakes: FakeActivities, workflow_id: str, run: RunInput | None = None, workflow_cls: type = STANDARD
) -> tuple[RunResult, WorkflowHistory]:
    """Run `Standard` (or `workflow_cls`) to its end (on `run`, else `run_input()`); `fakes.gate_decisions` answers."""
    async with started_standard(fakes, workflow_id, run, workflow_cls) as (_, handle):
        result = await handle.result()
        history = await handle.fetch_history()
    return result, history
