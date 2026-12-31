"""
Gate chat: a person talks a gate through with an agent before answering it (`docs/spec/asking-a-person.md`, Talking it through).

A built-in workflow: its run is the gated run's project's own, of the gate's chat task
`fact:<project>/gate-<run id>.<gate id>`, one per gate; the person's first message, which Chat on the gate's card sends
with the click, starts the run and is its first turn's prompt (`RunInput.resume_message`, `fact.api.gate_chats`). It runs on
the project's runner and pool, at its cost, in the pool's shared light sandbox as any chat's.

One `Interactive` step on fact's prompt `gate_chat`, opened on the API's context (`RunInput.opening_context`: the task,
its conversation, the gate's question, the gated run's steps, outputs and PRs, its untrusted text wrapped as data). Each
answer may carry a proposal: the gate's answer alone (`Proposal.gate_answer`), which the person edits in the chat and
sends to the gate as their own; or, when they ask for new tasks or a spec change, a plan.

It is a planning session (`planning`), whose plan is about the gated run's task (`RunInput.plan_task`). Its light
workspace holds the project's repositories, each on the session's own work branch from the default branch
(`fact/plan/gate-<...>`); the gated run's branch is only read, as `origin/<branch>` (`RunInput.task_branch`). Each turn
checkpoints the spec changes to the work branch, and **Commit plan** (`commit_plan`) lands them, writes the tasks and
does what the plan says of the gated run's task: answer its gate, stop its run, or neither.

An idle stop or Pause keeps the draft, and the next message resumes it. It ends once its gate does (answered, or its run
ended): the API stops it and discards what it did not commit. Its end notifies no one and reports nothing to its task
(`notify_end`).
"""

from fact.sdk import Interactive, Proposal, Workflow, claude_code, codex, first_usable, workflow

# Read, search and edit files, and run git: no general shell, so nothing of the repositories runs (Claude Code's names)
AGENT_TOOLS = ("Read", "Glob", "Grep", "Edit", "Write", "Bash(git:*)")
# Codex takes no such list, only a sandbox mode: it is given no `tools`, as with them each command starts in a sandbox of
# Codex's own, which cannot start in the pool's container. The container confines it, as it does Claude Code; no web
CODEX_ARGS = ("-c", 'web_search="disabled"')


@workflow("gate_chat")
class GateChat(Workflow):
    light_workspace = True  # the agent reads, searches, edits files and runs git: no setup, nothing executed
    planning = True  # checkpoints push the session's own work branch, never the gated run's; only the commit lands it
    notify_end = False  # it ends with its gate: no notification, nothing reported to its task
    harness = first_usable(
        [claude_code(model="opus", tools=AGENT_TOOLS), codex(model="gpt-6.3-astra", args=CODEX_ARGS)]
    )

    gate_chat = Interactive(
        "Talk the gate through",
        description="Talks the question a run asked through with a person, and proposes an answer.",
        prompt="gate_chat",
        output=Proposal,
    )

    async def steps(self) -> None:
        await self.gate_chat(self.input.opening_context, commit=self.commit_plan)
