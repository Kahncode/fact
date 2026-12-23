"""
Chat: a person talks a gate through with an agent before answering it (`docs/spec/asking-a-person.md`, Talking it through).

The run's subject is the project of the gated run; its task is the gate's chat task of the factory project
(`fact:_factory/gate-<run id>.<gate id>`), one per gate, whose page Chat on the gate's card opens; the person's first
message starts the run and is its first turn's prompt (`RunInput.resume_message`, `fact.api.gate_chats`). Like AI
edit's, its run belongs to the factory but works for the subject: its runner pool and harness credentials, its cost
(`runs.for_project_id`). Its light workspace holds the subject's repositories on the gated run's pushed branch, nothing
of them run, in the pool's shared light sandbox as any chat's.

One `Interactive` step on the factory's prompt `chat`, opened on the API's context (`RunInput.opening_context`: the task,
its conversation, the gate's question, the gated run's steps, outputs and PRs, its untrusted text wrapped as data). The
agent reads and searches, nothing else (`AGENT_TOOLS`): it changes no file, so its turns push nothing (`writes=False`),
and the workflow posts nothing. Each answer may carry the gate's proposed answer (`ProposedAnswer`), which the person
edits in the chat and sends as their own answer to the gate. The session takes the long wait between messages, so
leaving and coming back continues it, a worker restart too. It ends once its gate does (answered, or its run ended):
the API stops it. Its end notifies no one and reports nothing to its task (`notify_end`).
"""

from fact.sdk import Interactive, ProposedAnswer, Workflow, claude_code, workflow

AGENT_TOOLS = ("Read", "Glob", "Grep")  # reads the run's branch: no edit, no shell, no git


@workflow("chat")
class Chat(Workflow):
    light_workspace = True  # the agent reads the repositories, nothing of them runs
    notify_end = False  # it ends with its gate: no notification, nothing reported to its task
    harness = claude_code(model="opus", tools=AGENT_TOOLS)

    chat = Interactive("Talk the gate through", prompt="chat", output=ProposedAnswer, writes=False)

    async def steps(self) -> None:
        await self.chat(self.input.opening_context)
