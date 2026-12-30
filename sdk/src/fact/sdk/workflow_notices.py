"""
What a workflow tells a person, and what it reads to decide: a part of `FactWorkflow` (`fact.sdk.base`).

`docs/spec/workflow-sdk.md`, A workflow tells a person: fact sends only what no workflow may forget (a run that failed
or needs a person, a gate, PRs to review); whether a good end is news is the workflow's to say, with `self.notify`.
"""

from typing import TYPE_CHECKING

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.enums import ChangeSetState, NotificationSeverity, StartedBy
    from fact.core.notices import NoticeSeverity, NotificationChat, NotificationIcon
    from fact.core.run_output_keys import CHANGE_SET_KEY
    from fact.core.step_inputs import StepNotice

if TYPE_CHECKING:
    from fact.sdk.run import Run


class WorkflowNotices:
    if TYPE_CHECKING:

        @property
        def fact_run(self) -> Run: ...

    @property
    def task_name(self) -> str:
        """The task's title on one line, shortened when very long, for a notification's title: what fact's own use."""
        return self.fact_run.human.task_name

    @property
    def started_by_person(self) -> bool:
        """Whether a person started the run, not the scheduler."""
        return self.fact_run.input.started_by == StartedBy.PERSON

    @property
    def merged_by_fact(self) -> bool:
        """Whether fact merged every PR of the run's change set; False when a person merged or closed one."""
        run = self.fact_run
        merged = run.lifecycle.change_set_state() == ChangeSetState.MERGED
        return merged and {(pr.repo, pr.number) for pr in run.prs} <= run.fact_merged

    @property
    def nothing_to_change(self) -> str | None:
        """Why there was nothing to change, in the agent's words; None when none said so or the run has a change set."""
        return None if CHANGE_SET_KEY in self.fact_run.outputs else self.fact_run.nothing_to_do

    async def notify(  # noqa: PLR0913 - the notification's fields
        self,
        title: str,
        body: str = "",
        *,
        link: str | None = None,
        severity: NoticeSeverity = "info",
        icon: NotificationIcon | None = None,
        chat: NotificationChat | None = None,
    ) -> None:
        """
        Tell a person something worth telling: a notification in the project's Inbox, until it is read.

        Each call sends one. `body` is markdown, `link` the run's page by default. `icon` is its severity's by default,
        else `info`, `warning`, `error`, `done`, `pull_request`, `tasks`, `idea`, `experiment`, `cost`, `time`, `checks`
        or `secret`. `chat` adds a button that starts a planning chat with its message. It only informs, and never alerts a device
        whatever its severity: a workflow that needs an answer opens a gate (`self.gate`). fact itself tells of a run
        that failed or needs a person, a gate and PRs to review: never repeat those. A title over 300 characters is
        refused (`self.task_name` fits one). A dry run sends none, and one that cannot be sent never fails the run.
        """
        notice = StepNotice(
            title=title, body=body, link=link, severity=NotificationSeverity(severity), icon=icon, chat=chat
        )
        await self.fact_run.human.tell(notice)
