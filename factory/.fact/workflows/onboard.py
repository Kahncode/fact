"""
Onboard: a project's first `.fact/`, written with the person in a chat and opened as a PR (`docs/spec/onboarding.md`).

It is AI edit (`builtin/.fact/workflows/edit.py`) on a repository that has no usable `.fact/` yet. The project being
set up is named in its task's stored choices (`project`); its task is an edit session task (`fact:_factory/edit-<n>`)
that names this workflow, so its draft, its open PR and
a message continuing either work as AI edit's do (`fact.api.ai_edit`). It runs on the factory's runner pool, as the
project has no runner yet, in a light workspace of the home alone, nothing of the repository executed.

- `seed_home` gives an empty home its first commit, so the work branch has a base for its PR; any other is left as it is.
- `scaffold` (a `Script` in the sandbox, `fact-scaffold`) writes, where `.fact/` lacks them, `project.yaml` with
  `extends: stock` from New project's choices and `repo.yaml`, nothing else. A resumed draft has them already.
- `talk` (an `Interactive` step on the prompt `onboard`) fills them in from the repository and shows the person the
  commands it found, then changes what they ask. Its turns may change only `.fact/**`, and `check` runs
  `fact-check .fact` after each that changed a file: the agent fixes what it names on its next turn.

`fact-scaffold` and `fact-check` are named alone: the worker runs its own fact version's, installed on the runner
ahead (`fact.worker.fact_tools`), so nothing is fetched while the person waits.
- **Open PR** (`commit_pr`, refused until the last check passed) opens the PR and ends the run `succeeded`.

Nothing here waits for the merge, activates the project or connects a runner. The API makes the project `active` once
its home's default branch holds a valid `.fact/project.yaml` (`fact.api.onboarding_activation`), however it got there;
the page then offers Connect a runner.
"""

from fact.sdk import (
    Interactive,
    OnboardingChoices,
    PRDescription,
    ScaffoldInput,
    ScaffoldResult,
    Script,
    Stage,
    StepExecutor,
    Workflow,
    claude_code,
    seed_home,
    workflow,
)

ONBOARDED_PROJECT = "project"  # the project being set up, in its task's stored choices (`fact.core.onboarding`)
FACT_PATHS = (".fact/**",)  # the only paths a turn may change
# Read, search and edit files, and run git: no general shell, so nothing of the repository runs (Claude Code's names)
AGENT_TOOLS = ("Read", "Glob", "Grep", "Edit", "Write", "Bash(git:*)")

OPENING = (
    "Project `{project}`, home repository `{home}` (default branch `{branch}`). The person has just created the project"
    " and waits for you to speak first: fill in the config, then show them what you found."
)


@workflow("onboard")
class Onboard(Workflow):
    light_workspace = True  # the agent reads, searches, edits files and runs git: no setup, nothing executed
    planning = True  # checkpoints push the session's work branch; Open PR opens it as a PR, never merged by fact
    harness = claude_code(model="opus", tools=AGENT_TOOLS)

    scaffold = Script("Start .fact/", run=["fact-scaffold"], input=ScaffoldInput, output=ScaffoldResult)
    check = Script("Check .fact/", run=["fact-check", ".fact"], writes=False)
    talk = Interactive(
        "Set up .fact/", prompt="onboard", output=PRDescription, paths=FACT_PATHS, check=check, commit_label="Open PR"
    )
    push = Stage("Push the work branch", StepExecutor.SHELL)  # recorded by `push_branch`, at Open PR
    open_pr = Stage("Open the PR", StepExecutor.GITHUB)  # recorded by `open_change_set`, at Open PR

    async def steps(self) -> None:
        project = (self.input.onboarding_choices or {}).get(ONBOARDED_PROJECT) or self.input.project
        home = self.input.repos[0]
        if (
            self.input.opening_context
        ):  # a new session on the open PR: the API's continuation, its branch written already
            await self.talk(self.input.opening_context, commit=self.commit_pr)
            return
        await seed_home(self, home)
        choices = OnboardingChoices.stored(self.input.onboarding_choices)
        await self.scaffold(
            ScaffoldInput(project=project, home=home.full_name, default_branch=home.default_branch, choices=choices)
        )
        context = OPENING.format(project=project, home=home.full_name, branch=home.default_branch)
        await self.talk(context, commit=self.commit_pr)
