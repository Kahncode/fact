"""
The run's task, a component of the run: tell its source what the run is doing, and mark it done on the branch.

Each event goes through the `report_status` control activity, which applies it as `fact.core.tasks.events` says
(labels, comments, PR links, closing the issue). Reporting is best effort: a tracker outage must not fail a run.

`TaskStatusSteps` uses the run's `input`, `workspace`, `raise_if_stopped`, `human.notify` and `activity`. A run end that
holds the task (`fact.core.holds.HELD_ENDS`; which end is which: `fact.sdk.lifecycle`) also sends a `task_held` notification, once per run (`<run id>:held`).
"""

from collections.abc import Sequence

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import (
        MARK_TASK_DONE,
        REPORT_STATUS,
        MarkTaskDoneInput,
        ReportStatusInput,
        TaskEvent,
    )
    from fact.core.enums import NotificationKind
    from fact.core.holds import HELD_ENDS, held_text, held_title
    from fact.core.types import PRRef
    from fact.sdk.component import Component


class TaskStatusSteps(Component):
    async def report(self, event: TaskEvent, detail: str = "", prs: Sequence[PRRef] = ()) -> None:
        """Send `event` to the task's source, best effort: a failure is logged, and the run goes on."""
        run = self.run.input
        spec = ReportStatusInput(
            run_id=run.run_id,
            project=run.project,
            task_key=run.task.key,
            event=event,
            run_url=run.run_url,
            detail=detail,
            prs=list(prs),
        )
        try:
            await self.run.activity(REPORT_STATUS, spec, type(None))
        except ActivityError as exc:
            self.run.raise_if_stopped()  # a stop that cancelled the report must still stop the run
            workflow.logger.warning("report_status %s failed for run %s: %s", event, run.run_id, exc.cause or exc)

    async def report_end(self, event: TaskEvent, detail: str) -> None:
        """Report the run's end; one that holds the task also sends one `task_held` notification (best effort)."""
        await self.report(event, detail=detail)
        if (reason := HELD_ENDS.get(event)) is not None:
            key = self.run.input.task.key
            await self.run.human.notify(
                NotificationKind.TASK_HELD, held_title(key, reason), held_text(key, reason), key="held"
            )

    async def mark_done(self) -> bool:
        """Record the task's completion in a commit on the branch (a file task's file); False when nothing to do."""
        run = self.run.input
        handle = await self.run.workspace()
        spec = MarkTaskDoneInput(run_id=run.run_id, task=run.task, handle=handle, home_repo=run.home_repo)
        return await self.run.activity(MARK_TASK_DONE, spec, bool)
