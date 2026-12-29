"""
Results: a person talks results through with an agent and decides there (`docs/spec/experiments.md`, A chat on the results).

A built-in workflow: its run is the project's own, of a results chat's task
`fact:<project>/results-<subject>.<name>.<n>`, about one comparison, experiment or benchmark task. The person's first
message, which Chat or a next-step button sends with the click, starts the run and is its first turn's prompt
(`RunInput.resume_message`, `fact.api.results_chats`).

One `Interactive` step on fact's prompt `results`, opened on the API's context (`RunInput.opening_context`: the results,
the latest report, the endings of this chat and what they may name), in a light workspace holding the project's home
alone. `write_results` puts the runs and their agent steps' transcripts beside it, as files the agent reads.

It **starts as a discussion** (`discusses_first`), and may end as one: its turns may change nothing, and its answer may
carry one proposed ending (`ResultsAnswer.ending`), which only the person's click takes. An ending that starts runs is
the API's (`fact.api.results_endings`), which then stops this run. Ship, Try on live runs and Drop reach the session as
its `change` action: from that turn on it is an AI edit, whose turns may change only `.fact/**`, checked after each one
(`fact-check .fact`), and whose **Open PR** opens the work branch as a PR a person merges.

An idle stop or Pause keeps the draft, and the next message resumes it, still a discussion or already changing files
(`RunInput.changes_files`).
"""

from fact.sdk import (
    Interactive,
    PRDescription,
    ResultsAnswer,
    Script,
    Stage,
    StepExecutor,
    Workflow,
    claude_code,
    codex,
    first_usable,
    workflow,
)

FACT_PATHS = (".fact/**",)  # the only paths a turn may change, once the person took an ending that changes them
# Read, search and edit files, and run git: no general shell, so nothing of the repository runs (Claude Code's names)
AGENT_TOOLS = ("Read", "Glob", "Grep", "Edit", "Write", "Bash(git:*)")
# Codex takes no such list, only a sandbox mode: it is given no `tools`, as with them each command starts in a sandbox of
# Codex's own, which cannot start in the pool's container. The container confines it, as it does Claude Code; no web
CODEX_ARGS = ("-c", 'web_search="disabled"')
CHANGING = "The person already took an ending that changes `.fact/`: this chat changes files from its first turn."


@workflow("results")
class Results(Workflow):
    light_workspace = True  # the agent reads, searches, edits files and runs git: no setup, nothing executed
    planning = True  # checkpoints push the session's work branch; Open PR opens it as a PR, never merged by fact
    harness = first_usable(
        [claude_code(model="opus", tools=AGENT_TOOLS), codex(model="gpt-6.3-astra", args=CODEX_ARGS)]
    )

    check = Script(
        "Check .fact/",
        description="Checks that fact can load the workflows and settings, after each turn that changed them.",
        run=["fact-check", ".fact"],
        writes=False,
    )
    results = Interactive(
        "Talk the results through",
        description="Talks the results through with a person, and makes the change they decide on.",
        prompt="results",
        output=ResultsAnswer,
        paths=FACT_PATHS,
        check=check,
        commit_label="Open PR",
        discusses_first=True,
    )
    push = Stage(  # recorded by `push_branch`, at Open PR
        "Push the work branch",
        StepExecutor.SHELL,
        description="Pushes the chat's work branch when a person presses Open PR.",
        folded=True,
    )
    open_pr = Stage(  # recorded by `open_change_set`, at Open PR
        "Open the PR",
        StepExecutor.GITHUB,
        description="Opens the PR with the changes made in the chat, for a person to review and merge.",
    )

    async def steps(self) -> None:
        await self.write_results()
        context = self.input.opening_context
        if self.input.changes_files:
            context = f"{context}\n\n{CHANGING}"
        await self.results(context, commit=self.open_change)

    async def open_change(self, answer: ResultsAnswer) -> str:
        """Open the change as a PR, with the title and description the agent wrote."""
        return await self.commit_pr(PRDescription(title=answer.title or "", body=answer.body))
