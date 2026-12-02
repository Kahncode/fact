"""
Report: an agent investigates the repositories, reads nothing it changes, and files what it found as planned tasks.

For a scheduled task that reports instead of building (a security or architecture review): nobody is in the loop, so
there is no interactive session. One read-only `Agent` step answers a `Proposal` (the tasks to create and, rarely,
the edits to existing ones), which the run applies at once through the task source as `fact:planned` tasks (the
scheduler never starts those; a person promotes the ones worth doing, or presses Plan on one). The step's `summary`
is the report itself, shown on the run page. A run with no finding applies an empty proposal, so it ends `succeeded`
and does not hold its scheduled task; the proposal's `ready` flag is ignored (`ready` tasks would start at once).
"""

from fact.sdk import Agent, Proposal, Workflow, workflow


@workflow("report")
class Report(Workflow):
    light_workspace = True  # the agent reads, searches and runs git: no setup, nothing of the repositories executed

    report = Agent("Report", answer=Proposal, pr_text=False, writes=False)  # reads only: no checkpoint

    async def steps(self) -> None:
        proposal = (await self.report()).answer or Proposal()
        planned = proposal.model_copy(
            update={"create": [task.model_copy(update={"ready": False}) for task in proposal.create]}
        )
        await self.apply_proposal(planned)
