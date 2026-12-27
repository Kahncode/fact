"""
The run's task, a component of the run: tell its source what the run is doing.

Each event goes through the `report_status` control activity, which applies it as `fact.core.tasks.events` says
(labels, comments, PR links, closing the issue). Reporting is best effort: a tracker outage must not fail a run.

`TaskStatusSteps` uses the run's `input`, `workspace`, `raise_if_stopped`, `human.notify` and `activity`. A run end that
holds the task (`fact.core.holds.HELD_ENDS`; which end is which: `fact.sdk.lifecycle`) also sends a `task_held`
notification, once per run (`<run id>:held`), except a stopped run: a person ended it and knows, so it only holds.
"""

from collections.abc import Sequence

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import REPORT_STATUS
    from fact.core.activity_inputs import ReportStatusInput, TaskEvent
    from fact.core.enums import NotificationType
    from fact.core.holds import HELD_ENDS, held_text, held_title
    from fact.core.types import PRRef
    from fact.sdk.component import Component


class TaskStatusSteps(Component):
    async def report(self, event: TaskEvent, detail: str = "", prs: Sequence[PRRef] = (), event_key: str = "") -> None:
        """
        Send `event` to the task's source, best effort: a failure is logged, and the run goes on.

        `event_key` tells the event from another of the same in the run (a gate's id), so each gets its own comment.
        """
        run = self.run.input
        spec = ReportStatusInput(
            run_id=run.run_id,
            project=run.project,
            task_key=run.task.key,
            event=event,
            run_url=run.run_url,
            detail=detail,
            prs=list(prs),
            event_key=event_key,
        )
        try:
            await self.run.activity(REPORT_STATUS, spec, type(None))
        except ActivityError as exc:
            self.run.raise_if_stopped()  # a stop that canceled the report must still stop the run
            workflow.logger.warning("report_status %s failed for run %s: %s", event, run.run_id, exc.cause or exc)

    async def report_end(self, event: TaskEvent, detail: str) -> None:
        """Report the run's end; one that holds the task also sends one `task_held` notification (best effort)."""
        await self.report(event, detail=detail)
        # a stop is a person's own doing: it holds the task, but sends nothing
        if event != "stopped" and (reason := HELD_ENDS.get(event)) is not None:
            key = self.run.input.task.key
            human = self.run.human
            title = held_title(human.task_name, reason)
            body = held_text(key, reason)
            await human.notify(NotificationType.TASK_HELD, title, body, key="held", held_reason=reason)
