"""
Plan: a person and the planning agent turn an idea or a task into a plan and its tasks (`docs/spec/planning.md`).

One `Interactive` step on `.fact/prompts/plan.md`. The workspace is light: every repository checked out, no setup
command, nothing of the repositories executed. Each turn ends with a planning checkpoint: the spec and backlog edits
are pushed to the session's own work branch (`fact/plan/<...>`), never to the default branch or the task's branch. Every reply may carry the
current proposal (the tasks to create, the edits to existing ones, what becomes of the session's own task), stored on
the run as its `proposal` output, and says whether the plan is complete. Only then can the person commit: Commit plan
lands the spec through a PR from the work branch, squash-merged once GitHub's rules allow it, only if every file GitHub lists
for it is under the project's planning paths (`planning.direct_paths` in `.fact/project.yaml`), then writes the tasks through the task source, and the run ends; a commit that fails leaves the
session open, and committing again retries. A project names this workflow as its planner with `workflows.plan` in
`.fact/project.yaml`.
"""

from fact.sdk import Interactive, Proposal, Workflow, workflow

from ._harnesses import ASTRA, OPUS, OPUS_OR_ASTRA, SOL, SONNET


@workflow("plan")
class Plan(Workflow):
    sandbox_args = ("--ulimit", "core=0")  # no memory dump of a crashed process in a clone
    light_workspace = True  # the agent reads, searches, edits files and runs git: no setup, nothing executed
    planning = True  # checkpoints push the work branch; only the commit lands it, through a PR under the planning paths
    # planning is where a weak model costs most: every task it writes runs on it
    harness = OPUS_OR_ASTRA  # the framework's own sessions; the chat's is the person's pick

    # the person picks in the composer; a new chat starts on the first a runner pool can run: Opus, or Astra with Codex
    # alone. The model may change on any message, the harness for a new chat only
    plan = Interactive(
        "Plan",
        description="Turns an idea into a plan and the tasks to build it, in a chat with a person.",
        prompt="plan",
        output=Proposal,
        choices={"Opus": OPUS, "Sonnet": SONNET, "Astra": ASTRA, "Sol": SOL},
    )

    async def steps(self) -> None:
        await self.plan(commit=self.commit_plan)
