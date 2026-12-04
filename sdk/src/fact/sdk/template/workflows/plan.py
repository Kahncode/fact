"""
Plan: a person and the planning agent turn an idea or a task into a plan and its tasks (fact's stock planner).

One `Interactive` step on `.fact/prompts/plan.md`. The workspace is light: every repository checked out, no setup
command, nothing of the repositories executed. Each turn ends with a planning checkpoint: the spec and backlog edits
are pushed to the session's work branch (`fact/<safe key>`), never to the default branch. Every reply may carry the
current proposal (the tasks to create, the edits to existing ones, what becomes of the session's own task), stored on
the run as its `proposal` output, and says whether the plan is complete. Only then can the person commit: Commit plan
lands the spec through a PR from the work branch, squash-merged once its checks pass, only if every file GitHub lists
for it is under the project's planning paths (`planning.direct_paths` in `.fact/project.yaml`), then writes the tasks through the task source, and the run ends; a commit that fails leaves the
session open, and committing again retries. A project names this workflow as its planner with `workflows.plan` in
`.fact/project.yaml`. Change it as the project needs: it is the project's own code from here on.
"""

from fact.sdk import Interactive, Proposal, Workflow, claude_code, workflow


@workflow("plan")
class Plan(Workflow):
    light_workspace = True  # the agent reads, searches, edits files and runs git: no setup, nothing executed
    planning = True  # checkpoints push the work branch; only the commit lands it, through a PR under the planning paths
    # planning is where a weak model costs most: every task it writes runs on it
    harness = claude_code(model="opus")

    plan = Interactive("Plan", prompt="plan", output=Proposal)

    async def steps(self) -> None:
        await self.plan(commit=self.commit_plan)
