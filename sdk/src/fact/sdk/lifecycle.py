"""
The run lifecycle, a component of the run: the framework runs it around the project's `steps()`.

The `workflow(name)` decorator (`fact.sdk.base.define`) gives the class its Temporal run method, which calls
`run_lifecycle`: record the start (with the worker version the run is pinned to and the stage manifest the UI draws) and report it to the task, run
`steps()`, file the follow-ups its agents left (`fact.sdk.follow_ups`) on every end but a stop (a failed or
`needs_human` end and a Temporal failure included, so what an agent delivered is not lost with the run), then end the
run, whatever happened:

- `steps()` returns None (or a `RunResult` the project chose: `needs_human`, `failed`, `stopped`): the outcome is
  `succeeded`, or `nothing_to_do` when no step recorded an output, or when an agent said so (`Run.nothing_to_do`: its
  `nothing_to_do` answer, or its answer after a person did what it asked) and the run recorded only the tasks it
  filed; that reason is then its summary;
- a step ends the run (`RunEnded`: a required step that did not pass, a loop a person ended): its outcome;
- the workflow's code raises an error: outcome `failed`, its pool paused (`fact.sdk.workflow_errors`);
- a Temporal failure escapes `steps()`: outcome `failed`, and the workflow fails after its end is recorded;
- a person stopped the run (Stop on its page): `stop` (`fact.sdk.stop`).

Every end writes the run's handoff note first (`StopSteps.write_note`, best effort: a note that fails to write never
changes the end), so a run shown finished already has it and the task's next run gets it in its sessions' task block; then it reports the outcome to the task and records it,
in that order: recording the end frees the task, and the scheduler must find it held or closed already (`end_run`: a `succeeded` run with a change set reports its
state (but an AI edit's open PR, which its person reviews already: it reports
nothing, and its merge or close is recorded by the API, `fact.api.webhooks.change_set_ends`, and the task sync, `fact.api.sync.pull_requests`), one with only a `tasks` output, as a design's follow-ups, closes the task as `completed`, and `nothing_to_do`
closes it too, with the run's reason), sends the run-end notification
(`notify_run_end`: a scheduler run that ended well sends none), except a planning run's `stopped`, which reports and
sends nothing (idle, paused or discarded, the session keeps or loses its draft: not a failure, not a hold), tears the workspace down when the run succeeded and
every output is pushed (any other end leaves it on disk for a person; a `github` pool's run cancels its job instead,
`fact.sdk.github_runner`). Steps record what the run produced with
`record_output`; the change set records itself (`fact.sdk.pull_requests`).

`LifecycleSteps` uses the run's `start`, `outputs`, `prs`, `merged_by_fact`, `stop_requested`, `stops.stop`, `stops.write_note`,
`tasks.report_end`, `follow_up_steps.file`, `human` (notifications), `dry_runs`, `teardown` and
`record`, and the workflow's `steps`.

A dry run (`fact.sdk.dry_runs`) ends otherwise: it stores its result (`keep_result`) instead of writing the note,
reports nothing to its task, and sends no notification, and its workspace goes once its result
is kept, whatever its outcome.
"""

import asyncio

from temporalio import workflow
from temporalio.exceptions import FailureError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import RECORD_OUTPUT, RECORD_RUN_FINISHED, RECORD_RUN_STARTED, RECORD_STEP_OUTCOME
    from fact.core.activity_inputs import RecordOutputInput, RunFinishedInput, RunStartedInput, TaskEvent
    from fact.core.enums import (
        ChangeSetState,
        NotificationSeverity,
        NotificationType,
        OutputType,
        RunEndCause,
        RunOutcome,
        StartedBy,
    )
    from fact.core.notification_titles import run_end_title
    from fact.core.plan_subjects import PLAN_STOPS
    from fact.core.run_end import RunEnd
    from fact.core.run_output_keys import CHANGE_SET_KEY, TASKS_KEY
    from fact.core.step_inputs import StepOutcomeInput
    from fact.core.types import RunInput, RunOutput, RunResult
    from fact.sdk.component import Component
    from fact.sdk.outcomes import failure_summary, filed_tasks, raised_end
    from fact.sdk.run_workspace import is_chat
    from fact.sdk.workflow_errors import run_steps

BAD_ENDS = frozenset({RunOutcome.FAILED, RunOutcome.NEEDS_HUMAN})
DONE_ENDS = frozenset({RunOutcome.SUCCEEDED, RunOutcome.NOTHING_TO_DO})
# how a run's end reaches its task: a merged change set closes it, and so does a `succeeded` run with no change set
# but a `tasks` output (`completed`: what it filed was its work) and a `nothing_to_do` one (the work was already there,
# or a person did it); the others hold it (`fact:needs-human`,
# `task_held`), but a planning run's `stopped` says nothing (`_planning_stop`); a failed end says nothing (the scheduler retries it, and the run end that reaches the failure cap holds the task)
END_EVENTS: dict[RunOutcome, TaskEvent] = {
    RunOutcome.STOPPED: "stopped",
    RunOutcome.NEEDS_HUMAN: "needs_human",
    RunOutcome.NOTHING_TO_DO: "nothing_to_do",
}
CHANGE_SET_EVENTS: dict[str, TaskEvent] = {
    ChangeSetState.MERGED: "merged",
    ChangeSetState.CLOSED: "closed",
    ChangeSetState.OPEN: "pr_opened",
}


class LifecycleSteps(Component):
    failed_end: RunEnd | None = None  # the end a step gave the failure it raises, over `raised_end`'s

    async def run_lifecycle(self, run_input: RunInput) -> RunResult:
        """
        Run the lifecycle steps around `steps()` (module docstring) and return how the run ended.

        An error `steps()` raises ends the run (`fact.sdk.workflow_errors`). One the framework itself raises around it is
        a bug of fact: it fails the workflow task, which Temporal retries, so the run is not recorded as finished.
        """
        run = self.run
        run.start(run_input)
        version = workflow.info().get_current_deployment_version()  # from the workflow task: replay-safe
        started = RunStartedInput(
            run_id=run_input.run_id,
            worker_version=version.build_id if version else None,
            manifest=type(run.workflow).manifest(),
        )
        try:
            await run.record(RECORD_RUN_STARTED, started)
            await run.tasks.report("run_started")
            ended = await run_steps(run)
            if not run.stop_requested() and (ended is None or ended.outcome != RunOutcome.STOPPED):
                await run.follow_up_steps.file()
        except (FailureError, asyncio.CancelledError) as exc:  # a canceled activity may raise either
            if run.stop_requested():
                return await run.stops.stop()
            if isinstance(exc, FailureError):
                end = self.failed_end or raised_end(run)  # before the follow-ups, a step of their own
                await run.follow_up_steps.file()  # what the agents delivered is not lost with the failure
                failed = RunResult(outcome=RunOutcome.FAILED, summary=failure_summary(exc), end=end)
                await self.end_run(self._result(failed))
            raise
        result = self._result(ended)
        if run.stop_requested() and not self._done(result):
            return await run.stops.stop()  # stopped as it ended: free the branch for the restart
        return await self.end_run(result)

    async def end_run(self, result: RunResult, detail: str | None = None) -> RunResult:
        """
        Write the note, report the end (`detail`, else the summary), record it, notify, tear down.

        Recording the end frees the task and starts the pool's next one in the same request, so an end that holds or
        closes the task is reported before it: while the task is told, and the write retried, the run in progress keeps
        the task. A `failed` end tells the task nothing, so it frees it at once.
        """
        run = self.run
        run.stopping = True  # the run's work is over: a stop arriving now must not skip its bookkeeping
        dry = run.input.dry  # a dry run keeps its result, and tells no one: no note, report or notification
        if dry:
            result = await run.dry_runs.keep_result(result)
        else:
            await run.stops.write_note(result.outcome, result.summary)  # none if the stop path wrote it already
        finished = RunFinishedInput(run_id=run.input.run_id, outcome=result.outcome, end=result.end)
        event = None if dry else self._end_event(result)
        if event is not None:
            await self._report_end(event, result, detail)
        await run.record(RECORD_RUN_FINISHED, finished)
        if not dry:
            await self.notify_run_end(result)
        if (self._done(result) or self._chat_left(result) or self._dry_kept(result)) and not run.github_runner.enabled:
            await run.teardown()
        await run.github_runner.cancel()  # a `github` pool's job: its VM goes with it, so nothing is torn down there
        return result

    async def _report_end(self, event: TaskEvent, result: RunResult, detail: str | None) -> None:
        """Report `event`, the run's end, to its task (`detail`, else the summary), naming the tasks it filed when it closes it."""
        run = self.run
        if event == "completed":
            await run.tasks.report_end(event, filed_tasks(result))
        elif event == "nothing_to_do":
            filed = f"\n\nIt filed {filed}." if (filed := filed_tasks(result)) else ""
            await run.tasks.report_end(event, f"{result.summary if detail is None else detail}{filed}")
        else:
            await run.tasks.report_end(event, result.summary if detail is None else detail)

    async def record_output(self, output: RunOutput) -> None:
        """Record what the run produced, or how it changed (by `output.key`); unchanged, nothing is sent."""
        outputs = self.run.outputs
        if outputs.get(output.key) == output:
            return
        outputs[output.key] = output
        await self.run.record(RECORD_OUTPUT, RecordOutputInput(run_id=self.run.input.run_id, output=output))

    async def record_tasks(self, created: dict[str, str], edited: list[str]) -> None:
        """Add tasks the run created (key by ref) and edited to its `tasks` output, so it ends `succeeded`."""
        earlier = self.run.outputs.get(TASKS_KEY)
        data = earlier.data if earlier is not None else {"created": {}, "edited": []}
        tasks = {"created": {**data["created"], **created}, "edited": sorted({*data["edited"], *edited})}
        await self.record_output(RunOutput(output_type=OutputType.TASKS, key=TASKS_KEY, data=tasks))

    async def record_step_tasks(self, created: list[str], edited: list[str]) -> None:
        """
        Add tasks an Apply created and edited to the `tasks` output of the step that applied (`run.last_step`).

        The planning view's Apply runs after the turn that proposed, and a report's after its agent step: the run's last
        agent step is the one that produced them, and its side panel lists them. Nothing when the Apply wrote none.
        """
        step = self.run.last_step
        if step is None or step.step_id is None or not (created or edited):
            return
        earlier = step.outputs.get(TASKS_KEY)
        earlier = earlier if isinstance(earlier, dict) else {}
        tasks = {
            "created": list(dict.fromkeys([*earlier.get("created", []), *created])),
            "edited": list(dict.fromkeys([*earlier.get("edited", []), *edited])),
        }
        outputs = {**step.outputs, TASKS_KEY: tasks}
        self.run.last_step = step.model_copy(update={"outputs": outputs})
        await self.run.record(
            RECORD_STEP_OUTCOME, StepOutcomeInput(run_id=self.run.input.run_id, step_id=step.step_id, outputs=outputs)
        )

    def change_set_state(self) -> str | None:
        """Return the state of the run's change set (`ChangeSetState`), or None before one is opened."""
        change_set = self.run.outputs.get(CHANGE_SET_KEY)
        return change_set.state if change_set is not None else None

    async def notify_run_end(self, result: RunResult) -> None:
        """
        Notify how the run ended: `prs_ready` with its change set open, `run_failed` if it failed or needs a person.

        A run that waited for its PRs to merge or close was told `prs_ready` before that wait. Any other end sends
        `run_finished` only for a run a person started (`RunInput.started_by`), except `nothing_to_do`, which always
        does, as a warning. A change set fact merged itself (`merged_by_fact`) needs no one, so that end sends nothing,
        and neither does a planning run's `stopped` (its draft waits in Chats, `fact.sdk.interactive_drafts`) nor
        an editing session's open PR (AI edit's Open PR: the person who asked for it reviews it on GitHub), nor a
        workflow that notifies no end (`notify_end`: a gate's chat), nor a workflow code error, whose paused pool is the
        project's one notification.
        """
        if self._planning_stop(result) or not type(self.run.workflow).notify_end:
            return
        if result.end is not None and result.end.cause == RunEndCause.CODE_ERROR:
            return
        state = self.change_set_state() if result.outcome == RunOutcome.SUCCEEDED else None
        human = self.run.human
        if state == ChangeSetState.MERGED and self.run.merged_by_fact:
            return
        if state == ChangeSetState.OPEN:
            if not type(self.run.workflow).planning:  # an editing session's PR: its person reviews it already
                await human.notify_prs_ready(result.prs, result.summary)
            return
        severity = None
        if result.outcome in BAD_ENDS:
            notification_type = NotificationType.RUN_FAILED
        elif result.outcome == RunOutcome.NOTHING_TO_DO:
            notification_type, severity = NotificationType.RUN_FINISHED, NotificationSeverity.WARNING
        elif self.run.input.started_by == StartedBy.PERSON:
            notification_type = NotificationType.RUN_FINISHED
        else:
            return  # routine progress: a scheduler run that ended well notifies no one
        title = run_end_title(human.task_name, result.outcome, state)
        link = result.prs[0].url if result.prs else None
        await human.notify(notification_type, title, result.summary, link, severity=severity)

    def _result(self, ended: RunResult | None) -> RunResult:
        """
        Return the run's end with its outputs and PRs: `succeeded` unless the project said otherwise, if it made any.

        A run that made none, or only filed tasks while an agent said it had nothing to do (`Run.nothing_to_do`), ends
        `nothing_to_do`, the agent's reason its summary.
        """
        outputs = list(self.run.outputs.values())
        outcome = RunOutcome.SUCCEEDED if ended is None else ended.outcome
        reason = self.run.nothing_to_do
        only_filed = reason is not None and all(o.key == TASKS_KEY for o in outputs)
        if outcome == RunOutcome.SUCCEEDED and (not outputs or only_filed):
            outcome = RunOutcome.NOTHING_TO_DO
        summary = ended.summary if ended is not None and ended.summary else ""
        if not summary:
            nothing = reason if outcome == RunOutcome.NOTHING_TO_DO else None
            summary = nothing or ", ".join(o.url for o in outputs if o.url)
        end = ended.end if ended is not None else None
        return RunResult(outcome=outcome, prs=list(self.run.prs), summary=summary, outputs=outputs, end=end)

    @staticmethod
    def _done(result: RunResult) -> bool:
        """Say whether the run did its work and every output is pushed: then nothing is left on the workspace."""
        return result.outcome in DONE_ENDS and all(o.pushed for o in result.outputs)

    def _dry_kept(self, result: RunResult) -> bool:
        """Whether a dry run's result is kept (every output pushed: its bundles stored), so nothing stays on disk."""
        return self.run.input.dry and all(o.pushed for o in result.outputs)

    def _chat_left(self, result: RunResult) -> bool:
        """
        Whether a chat's workspace is still to go: nothing of a chat stays on disk once its run ends.

        A `stopped` chat tore it down already (`StopSteps.wind_down`); any other end (a failure included) does it here.
        """
        return is_chat(type(self.run.workflow)) and result.outcome != RunOutcome.STOPPED

    def _planning_stop(self, result: RunResult) -> bool:
        """Whether the run ended `stopped` telling its task nothing: a planning session's, or one a plan's commit ended."""
        stopped = result.outcome == RunOutcome.STOPPED  # a plan's (`PLAN_STOPS`): its task is closed, or waits released
        return stopped and (type(self.run.workflow).planning or workflow.cancellation_reason() in PLAN_STOPS)

    def _end_event(self, result: RunResult) -> TaskEvent | None:
        if self._planning_stop(result) or not type(self.run.workflow).notify_end:
            return None
        if result.outcome == RunOutcome.NOTHING_TO_DO and type(self.run.workflow).planning:
            return None  # a planning run's task is the one it plans: it stays open, as after a stop
        if result.outcome != RunOutcome.SUCCEEDED:
            return END_EVENTS.get(result.outcome)
        if (state := self.change_set_state()) is not None:
            # an editing session's open PR (AI edit, setup): its person reviews it already, nothing holds the task
            reviewed = state == ChangeSetState.OPEN and type(self.run.workflow).planning
            return None if reviewed else CHANGE_SET_EVENTS.get(state)
        # only the tasks it filed (a design's follow-ups): its work is done, so the task closes; a planning run's task
        # is the one it plans, and stays open
        if TASKS_KEY in self.run.outputs and not type(self.run.workflow).planning:
            return "completed"
        return None
