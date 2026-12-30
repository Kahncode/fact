"""
Report: an agent investigates the repositories, reads nothing it changes, and files what it found as planned tasks.

For a scheduled task that reports instead of building (a security or architecture review): nobody is in the loop, so
there is no interactive session. One read-only `Agent` step answers a `Proposal` (the tasks to create and, rarely,
the edits to existing ones), which the run applies at once through the task source as `fact:planned` tasks (the
scheduler never starts those; a person promotes the ones worth doing, or presses Plan on one). The step's `summary`
is the report itself, shown on the run page. The run tells a person once, whatever it found: the summary, a link to each
task filed, and a chat that goes through them all, since a report's findings are weighed against each other. A run with no finding applies an empty proposal, so it ends
`succeeded` and does not hold its scheduled task; the proposal's `ready` flag is ignored (`ready` tasks would start at
once). Only `create` is applied: its `edit` and `close` lists are dropped in code. A task may only name another task of the proposal as its parent or dependency: its
references to any other task are dropped too, whatever the prompt says, since an injected agent
must not touch tasks it did not file. The step
cannot ask a person (`ask=False`: no `needs_human` gate, no `answer` session in the manifest): an agent that is blocked
ends the run `needs_human`, which holds the scheduled task and notifies.
"""

from fact.sdk import Agent, NotificationChat, Proposal, Workflow, workflow

from ._harnesses import OPUS_OR_ASTRA


@workflow("report")
class Report(Workflow):
    sandbox_args = ("--ulimit", "core=0")  # no memory dump of a crashed process in a clone
    light_workspace = True  # the agent reads, searches and runs git: no setup, nothing of the repositories executed
    harness = OPUS_OR_ASTRA  # a report is only as good as its search: a weak model misses what is there

    report = Agent(
        "Report",
        description="Investigates the repositories and files what it finds as planned tasks.",
        answer=Proposal,
        pr_text=False,
        writes=False,  # reads only
        ask=False,  # nobody to ask
    )

    async def steps(self) -> None:
        result = await self.report()
        proposal = result.answer or Proposal()
        refs = {task.ref for task in proposal.create}
        filed = [
            task.model_copy(
                update={
                    "ready": False,
                    "parent": task.parent if task.parent in refs else None,
                    "depends_on": [name for name in task.depends_on if name in refs],
                }
            )
            for task in proposal.create
        ]
        # `edit` and `close` are dropped: a report only files tasks
        created = (await self.write_tasks(Proposal(create=filed))).created
        await self._tell(result.summary, [(created[task.ref], task.title) for task in filed if task.ref in created])

    async def _tell(self, summary: str, tasks: list[tuple[str, str]]) -> None:
        """Send the report's one notification: its `summary`, and the `tasks` it filed (key and title), if any."""
        if not tasks:
            await self.notify(f"{self.task_name}: nothing worth a task", summary)
            return
        one = len(tasks) == 1
        listed = "\n".join(f"- {key} {' '.join(title.split())}" for key, title in tasks)  # a key shows as its link
        keys = ", ".join(key for key, _ in tasks)
        await self.notify(
            f"{self.task_name}: {'1 task' if one else f'{len(tasks)} tasks'} to review",
            f"{summary}\n\n{listed}",
            chat=NotificationChat(  # sent as the person's own words: keys only, nothing the agent wrote
                label="Plan this task" if one else "Plan these tasks",
                message=f"Go through these tasks a report filed with me, and plan the ones worth doing: {keys}.",
            ),
        )
