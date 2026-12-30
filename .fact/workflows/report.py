"""
Report: an agent investigates the repositories, reads nothing it changes, and files what it found as planned tasks.

For a scheduled task that reports instead of building (a security or architecture review): nobody is in the loop, so
there is no interactive session. One read-only `Agent` step answers a `Proposal` (the tasks to create and, rarely,
the edits to existing ones), which the run applies at once through the task source as `fact:planned` tasks (the
scheduler never starts those; a person promotes the ones worth doing, or presses Plan on one). The step's `summary`
is the report itself, shown on the run page. Each task filed is one `task_filed` item in the Inbox, with Plan and Drop
while it is planned, so processing a report is a pass over the Inbox. A run with no finding applies an empty proposal, so it ends
`succeeded` and does not hold its scheduled task; the proposal's `ready` flag is ignored (`ready` tasks would start at
once). Only `create` is applied: its `edit` and `close` lists are dropped in code. A task may only name another task of the proposal as its parent or dependency: its
references to any other task are dropped too, whatever the prompt says, since an injected agent
must not touch tasks it did not file. The step
cannot ask a person (`ask=False`: no `needs_human` gate, no `answer` session in the manifest): an agent that is blocked
ends the run `needs_human`, which holds the scheduled task and notifies.
"""

from fact.sdk import Agent, Proposal, Workflow, workflow

from ._harnesses import OPUS_OR_ASTRA


@workflow("report")
class Report(Workflow):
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
        proposal = (await self.report()).answer or Proposal()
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
        # `edit` and `close` are dropped: a report only files tasks; nobody watches, so one inbox item per task filed
        await self.apply_proposal(Proposal(create=filed), notify=True)
