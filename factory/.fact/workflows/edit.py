"""
Edit: a project admin changes a project's `.fact/` by talking to an agent, and gets a PR to review (AI edit).

`docs/spec/ui-chats.md`, AI edit. The run's subject is the project being edited; its task is a session task of the
factory project (`fact:_factory/edit-<n>`), the person's first message its body (empty: the agent speaks first). The
run belongs to the factory but runs on the subject's runner pool, with its harness credentials, and its cost counts
toward the subject (the API sets both at its start, `runs.for_project_id`). It runs on the factory's own code and
prompts, so it works on a project whose `.fact/` is refused.

One `Interactive` step on the factory's prompt `edit`, given fact's SDK API snapshot (`$sdk_api`) and the authoring
rules (`$shared_authoring_*`, one text per domain, which the docs for agents publish too), in a light workspace: the subject's home alone, checked out on the session's work branch, nothing of it run.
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
    workflow,
)

FACT_PATHS = (".fact/**",)  # the only paths a turn may change
# Read, search and edit files, and run git: no general shell, so nothing of the repository runs (Claude Code's names)
AGENT_TOOLS = ("Read", "Glob", "Grep", "Edit", "Write", "Bash(git:*)")

OPENING = (
    "The person opened AI edit without a first message: speak first. Read the home's `.fact/` and the SDK snapshot"
    " below (its `version` is the factory's fact version), say in a few lines what is out of date (a `fact` range the"
    " factory moved past, what `fact-check` would refuse, SDK features the workflows do not use yet), and ask what"
    " they would like to change. Change nothing before they answer."
)
STARTED = "The person's first message is the task's description above: start on it."
CONTINUED = "{context}\n\nStart on the review comments and on the person's new message, if any (below)."


@workflow("edit")
class Edit(Workflow):
    light_workspace = True  # the agent reads, searches, edits files and runs git: no setup, nothing executed
    planning = True  # checkpoints push the session's work branch; Open PR opens it as a PR, never merged by fact
    harness = claude_code(model="opus", tools=AGENT_TOOLS)

    check = Script("Check .fact/", run=["fact-check", ".fact"], writes=False)
    edit = Interactive(
        "Edit .fact/", prompt="edit", output=PRDescription, paths=FACT_PATHS, check=check, commit_label="Open PR"
    )
    push = Stage("Push the work branch", StepExecutor.SHELL)  # recorded by `push_branch`, at Open PR
    open_pr = Stage("Open the PR", StepExecutor.GITHUB)  # recorded by `open_change_set`, at Open PR

    async def steps(self) -> None:
        if self.input.opening_context:  # a new session on an edit whose PR is open: the API's continuation
            context = CONTINUED.format(context=self.input.opening_context)
        else:
            context = STARTED if self.input.task.body.strip() else OPENING
        await self.edit(context, commit=self.commit_pr)
