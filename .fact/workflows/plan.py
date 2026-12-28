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

from fact.sdk import Interactive, Proposal, Workflow, claude_code, codex, workflow

OPUS = claude_code(model="opus")


@workflow("plan")
class Plan(Workflow):
    light_workspace = True  # the agent reads, searches, edits files and runs git: no setup, nothing executed
    planning = True  # checkpoints push the work branch; only the commit lands it, through a PR under the planning paths
    # planning is where a weak model costs most: every task it writes runs on it
    harness = OPUS

    # the person picks in the composer: Opus by default, Sonnet on the same session, Sol and Astra on Codex for a new chat
    plan = Interactive(
        "Plan",
        prompt="plan",
        output=Proposal,
        choices={
            "Opus": OPUS,
            "Sonnet": claude_code(model="sonnet"),
            "Sol": codex(model="gpt-6.2-sol"),
            "Astra": codex(model="gpt-6.3-astra"),
        },
    )

    async def steps(self) -> None:
        await self.plan(commit=self.commit_plan)
