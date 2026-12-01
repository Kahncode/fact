"""
Plan: a person and the planning agent turn an idea or a task into a plan and its tasks (`docs/spec/08-planning.md`).

One `Interactive` step on `.fact/prompts/plan.md`. The workspace is light: every repository checked out, no setup
command, nothing of the repositories executed. Each turn ends with a planning checkpoint: the spec and backlog edits
land on the default branch, only under the project's planning paths (`planning.direct_paths` in `.fact/project.yaml`);
a commit outside them pushes nothing, and the agent hears of it with the next message. Every reply may carry the
current proposal (the tasks to create and the edits to existing ones); Apply writes it through the task source (the
`apply_proposal` control activity), as many times as the person likes; Finish ends the run. A project names this
workflow as its planner with `workflows.plan` in `.fact/project.yaml` (fact's own does not set it yet: `main`'s
parser refuses the field; `tasks/backlog.md`, Planning).
"""

from fact.sdk import Interactive, Proposal, Workflow, workflow


@workflow("plan")
class Plan(Workflow):
    light_workspace = True  # the agent reads, searches, edits files and runs git: no setup, nothing executed
    planning = True  # checkpoints push to the default branch, under the planning paths

    plan = Interactive("Plan", prompt="plan", output=Proposal)

    async def steps(self) -> None:
        await self.plan(apply=self.apply_proposal)
