"""
Edit: a project admin changes a project's `.fact/` by talking to an agent, and gets a PR to review (AI edit).

`docs/spec/ui-chats.md`, AI edit. A built-in workflow (`docs/spec/project-config.md`, Built-in workflows): its run is the
project's own, of its session task `fact:<project>/edit-<n>`, the person's first message its body, on the project's
runner and pool, at its cost. It runs on fact's own code and prompts, served apart from the project's `.fact/`, so it
works on a project whose `.fact/` is refused.

One `Interactive` step on fact's prompt `edit`, given fact's SDK API snapshot (`$sdk_api`) and the authoring
rules (`$shared_authoring_*`, one text per domain, which the docs for agents publish too), in a light workspace: the
project's home alone, checked out on the session's work branch, nothing of it run.
It is a planning session (`planning`): each turn checkpoints to the work branch, and an idle stop or Pause keeps the
draft (Resume, Discard), as planning's. Its turns may change only `.fact/**` (`paths`): a turn that changed another path
is restored to where it started and pushes nothing. After each turn that changed a file `check` runs `fact-check .fact`
in the sandbox, the worker's own fact version installed on the runner ahead (`fact.worker.fact_tools`: nothing fetched
during a turn), and the session's status says whether it passed; a turn that changed nothing keeps the last result. **Open PR** (`commit_pr`, the session's commit) is refused until the last check passed; it pushes
the work branch, opens the PR on the home with the agent's title and summary (the step's output) and ends the run
`succeeded` with its change set `open`. fact never merges it and checks nothing on GitHub: the person reviews it.
A new session on an edit whose PR is open opens on the API's continuation (`RunInput.opening_context`: the conversation,
the PR and its review comments), the person's new message its run's instruction.
"""

from fact.sdk import (
    Interactive,
    PRDescription,
    Script,
    Stage,
    StepExecutor,
    Workflow,
    claude_code,
    codex,
    first_usable,
    workflow,
)

FACT_PATHS = (".fact/**",)  # the only paths a turn may change
# Read, search and edit files, and run git: no general shell, so nothing of the repository runs (Claude Code's names)
AGENT_TOOLS = ("Read", "Glob", "Grep", "Edit", "Write", "Bash(git:*)")
# Codex takes no such list, only a sandbox mode: it is given no `tools`, as with them each command starts in a sandbox of
# Codex's own, which cannot start in the pool's container. The container confines it, as it does Claude Code; no web
CODEX_ARGS = ("-c", 'web_search="disabled"')

STARTED = "The person's first message is the task's description above: start on it."
CONTINUED = "{context}\n\nStart on the review comments and on the person's new message, if any (below)."


@workflow("edit")
class Edit(Workflow):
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
    edit = Interactive(
        "Edit .fact/",
        description="Changes the project's workflows and settings in a chat with a person.",
        prompt="edit",
        output=PRDescription,
        paths=FACT_PATHS,
        check=check,
        commit_label="Open PR",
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
        continuation = self.input.opening_context  # a new session on an edit whose PR is open
        context = CONTINUED.format(context=continuation) if continuation else STARTED
        await self.edit(context, commit=self.commit_pr)
