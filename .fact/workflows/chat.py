"""
Chat: a person talks with an agent, which may end in an answer, a plan, a change of `.fact/` or a plan and that change.

One conversation whatever it was opened on (`docs/spec/ui-chats.md`, Chats), a run's gate and a comparison's, an
experiment's or a benchmark task's results included: one `Interactive` step on
`.fact/prompts/chat.md`, its context what the API says it was opened on (`RunInput.opening_context`, empty when the task
says it all). On a gate it may propose the gate's answer, and its plan is about the gated run's task
(`RunInput.plan_task`); it ends with its gate, telling no one. On results the SDK writes their runs and transcripts in
`results/`, beside the clones, and it may propose an ending, which only the person's click takes; one that changes
`.fact/` is the agent's next message, in the same chat. A project names this workflow with `workflows.chat` in
`.fact/project.yaml`.

The workspace is light: every repository checked out, no setup command, nothing of the repositories executed. fact's
docs for agents are files beside the clones (`fact_docs`), which the agent reads only when it changes `.fact/`. A turn
may change the project's planning paths (`planning.direct_paths`) and the home's `.fact/**` (`chat_paths`): one that
changed another path is restored and pushes nothing. Each turn ends with a planning checkpoint on the chat's own work
branch (`fact/plan/<...>`), never the default branch's or the task's, and one that changed `.fact/` is checked
(`check`).

Every reply may carry the current proposal, stored on the run as its `proposal` output, and says whether it is complete.
Only then can the person commit (`commit_plan`): the spec lands through a PR squash-merged once GitHub's rules allow
it, without any `.fact/` file, then the tasks are written, then the `.fact/` change opens as a PR (`push`, `open_pr`)
that a person reviews and fact never merges. A commit that fails leaves the chat open, and committing again does what is
left.
"""

from fact.sdk import Interactive, Proposal, Script, Stage, StepExecutor, Workflow, workflow

from ._harnesses import ASTRA, OPUS, OPUS_OR_ASTRA, SOL, SONNET


@workflow("chat")
class Chat(Workflow):
    sandbox_args = ("--ulimit", "core=0")  # no memory dump of a crashed process in a clone
    light_workspace = True  # the agent reads, searches, edits files and runs git: no setup, nothing executed
    planning = True  # checkpoints push the work branch; only the commit lands it, through a PR under the planning paths
    fact_docs = True  # the SDK reference and the authoring rules, as files the agent reads when it changes `.fact/`
    # planning is where a weak model costs most: every task it writes runs on it
    harness = OPUS_OR_ASTRA  # the framework's own sessions; the chat's is the person's pick

    check = Script(
        "Check .fact/",
        description="Checks that fact can load the workflows and settings, after each turn that changed them.",
        run=["fact-check", ".fact"],
        writes=False,
    )
    # the person picks in the composer; a new chat starts on the first a runner pool can run: Opus, or Astra with Codex
    # alone. The model may change on any message, the harness for a new chat only
    chat = Interactive(
        "Chat",
        description="Answers a person, and turns what they agree on into a plan, its tasks or a change of `.fact/`.",
        prompt="chat",
        output=Proposal,
        choices={"Opus": OPUS, "Sonnet": SONNET, "Astra": ASTRA, "Sol": SOL},
        chat_paths=True,
        check=check,
    )
    push = Stage(  # recorded by `push_branch`, at the commit
        "Push the .fact/ change",
        StepExecutor.SHELL,
        description="Pushes the chat's change of `.fact/` when a person commits it.",
        folded=True,
    )
    open_pr = Stage(  # recorded by `open_change_set`, at the commit
        "Open the .fact/ PR",
        StepExecutor.GITHUB,
        description="Opens the chat's change of `.fact/` as a PR, for a person to review and merge.",
        hidden_until_started=True,
    )

    async def steps(self) -> None:
        await self.chat(self.input.opening_context, commit=self.commit_plan)
