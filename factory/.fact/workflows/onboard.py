"""
Onboard: take a repository in any state to an active project (`docs/spec/onboarding.md`, Onboarding a project).

The run's subject is the project being onboarded; its workspace is light, the subject's home a worktree of the
runner's repository cache (filled blobless) on the factory's runner pool, in fact's stock light image on `docker`, with
no setup command and nothing of the repository executed in a factory process.

- `detect` reads GitHub: an unreachable, archived or read-only home, or one a project is registered with already,
  ends the run `needs_human` saying why; an open onboarding PR an earlier run left is waited on again (`ship` reuses
  it, nothing is written); otherwise the run starts from what is on the default branch.
- `connect` (a gate opened beside the other stages, `open_gate`) is the project's runner: it opens once `detect`
  found a home to onboard, the other stages go on meanwhile, and it is awaited only before `activate`. The API answers
  it at the first heartbeat of the project's pool (its data the machine id), and a person's Connect later (approving
  it in the onboarding view or on its card, as whoever answers `review`) answers it too, so activation never waits on
  a machine. Its card (`card: connect`) offers Connect a runner, which opens the project's onboarding view, and
  Connect later: never a reject.
- The person's choices come from the task, asked by New project before the run started (`OnboardingChoices`, the run
  input's `onboarding_choices`; no `configure` gate): its task source and runner pool. An empty
  home first gets its first commit (`seed_home`).
- `scaffold` (a `Script` in the sandbox, `fact-scaffold`) writes, where `.fact/` lacks them, `project.yaml` with
  `extends: stock` (the project's workflows, hooks and prompts are fact's own) from the choices (even where a
  restarted run's branch has one already) and `repo.yaml`, nothing else.
- `write` (an `Agent`) fills in what the scaffold left to fill: each `repo.yaml`'s setup, lint, test and build
  commands and `project.yaml`, from the CI workflows first, then the package manifests, then the README, and cites
  where each came from in its `notes` for `review`. It runs where the scaffold wrote into a repository with
  code (never for an empty one, nor for a `.fact/` a person wrote whole), and again on each note `review` sends back.
- `check` (`Checks`) runs `fact-check .fact` as a `Script` in the sandbox, as this `.fact/` is not trusted yet; its
  fix is an agent session at `write`'s stage, with its tools, on the prompt `repair`: given the check's output, fact's
  SDK API snapshot and the authoring rules, it ports workflows written for an older SDK, moves the `fact` range and
  completes what is missing. Out of fixes, the `needs_human` gate asks (Try again checks again, Stop ends the run).
- `setup` (`SetupChecklist`, a control activity) reads the repository setup checklist of the home and its task
  repository (`docs/spec/github.md`, Repository setup), once, after the first `check`; the onboarding view
  shows it as advice. It never fails the run and never waits for a person.
- `review` (a gate, `card: review`) shows the `.fact/` diff as the agents left it (`scaffold` again, `diff_only`) and
  `write`'s notes. Open PR approves it, which opens the onboarding PR, or, when the default branch's `.fact/` needed no
  change, the button is Activate project, which activates the project at once; Request changes rejects it with a note,
  which goes back to `write` with it; Stop stops the run. A reject without a note (only through the API) ends the run
  `needs_human`.
- `ship` (`ChangeSet(on_green="wait")`) opens the onboarding PR on the home and waits for it on GitHub; a closed PR
  ends the run `stopped`. Once it is merged and `connect` answered, `activate` makes the project `active`, creates fact's labels on its task
  repository when its tasks are GitHub issues and closes the task as completed; a repository `project.yaml` lists beyond
  the home waits for an admin of it to confirm it (no run gets a token for it until then). A `project.yaml` the API
  cannot read leaves the project `onboarding` and ends the run `needs_human` saying why.

Neither agent session runs the repository: both read, search and edit files and run git, nothing else (`AGENT_TOOLS`, the
tools of `write`'s harness and the only tools their sessions get). Their prompts are the factory's own (`../prompts/`), never the repository's.
Both scripts run fact's SDK from `main` with `uvx`, as a project's CI checks its `.fact/` (`fact.core.fact_check`).
"""

from fact.sdk import (
    Activate,
    Agent,
    AgentResult,
    ChangeSet,
    Checks,
    Detect,
    GateDecision,
    Home,
    HomeState,
    OnboardingChoices,
    PendingGate,
    PRDescription,
    RunOutcome,
    RunResult,
    ScaffoldInput,
    ScaffoldResult,
    Script,
    SetupChecklist,
    Stage,
    StepExecutor,
    Workflow,
    claude_code,
    seed_home,
    workflow,
)

FACT_SDK = "fact-sdk @ git+https://github.com/Kahncode/fact@main#subdirectory=sdk"
UVX = ["uvx", "--python", "3.15", "--from", FACT_SDK]
TEMPLATED = (HomeState.EMPTY, HomeState.NO_FACT)  # a home without `project.yaml`: the person's choices write it
PR_TITLE = "chore(fact): onboard this repository onto fact"
CONNECT_SUMMARY = "This project needs a machine to run its tasks."
# the cards of onboarding's two gates, in their details' `card` (`fact.core.enums.GateCard`), with `subject` the
# project: the Inbox and the Needs you card show their own buttons for them
REVIEW_CARD = "review"
CONNECT_CARD = "connect"
# Read, search and edit files, and run git: no general shell, so nothing of the repository runs (Claude Code's names)
AGENT_TOOLS = ("Read", "Glob", "Grep", "Edit", "Write", "Bash(git:*)")


async def no_ci_fix(change_set: object, run: object, context: str) -> bool:  # noqa: ARG001 - the slot's shape
    """Fix nothing (the `ci_fix` slot): failing CI on the onboarding PR ends the run `needs_human`."""
    return False


async def describe(change_set: object, run: object) -> PRDescription:  # noqa: ARG001 - the slot's shape
    """Return the onboarding PR's title and body."""
    body = (
        "fact's onboarding wrote this repository's `.fact/` (the project's config, its workflows and their prompts),"
        " and `fact-check .fact` passed on it. Merging it makes the project active in fact: from then on fact runs"
        " its tasks with these workflows."
    )
    return PRDescription(title=PR_TITLE, body=body)


@workflow("onboard")
class Onboard(Workflow):
    light_workspace = True  # no setup command, nothing of the repository executed
    shallow_clone = True  # the repository cache is filled blobless: only the files read are fetched

    detect = Detect("Detect the repository")
    connect = Stage("Connect a runner", StepExecutor.GATE)  # beside the others: awaited only before `activate`
    scaffold = Script("Scaffold .fact/", run=[*UVX, "fact-scaffold"], input=ScaffoldInput, output=ScaffoldResult)
    write = Agent("Fill in the config", harness=claude_code(tools=AGENT_TOOLS), pr_text=False)
    check = Checks(
        fix=write,  # a session at `write`'s stage, with its tools, on the prompt `repair`
        fix_prompt="repair",
        script=Script("Check .fact/", run=[*UVX, "fact-check", ".fact"], writes=False),
        needs_change=False,  # a home's `.fact/` is checked even when the scaffold changed nothing in it
    )
    setup = SetupChecklist("Repository setup")  # advice only: never fails the run, never waits
    review = Stage("Review .fact/", StepExecutor.GATE)
    ship = ChangeSet("Onboarding PR", ci_fix=no_ci_fix, max_ci_fixes=0, on_green="wait", describe=describe)
    activate = Activate("Activate the project")

    async def steps(self) -> RunResult | None:
        home = await self.detect()
        if home.ends:
            return RunResult(outcome=RunOutcome.NEEDS_HUMAN, summary=home.reason)
        connect = {"summary": CONNECT_SUMMARY, "card": CONNECT_CARD, "subject": self._subject()}
        connection = await self.open_gate(self.connect, connect)
        if home.state != HomeState.PR_OPEN:
            written = await self._written(home)
            if written is None:
                return RunResult(outcome=RunOutcome.NEEDS_HUMAN, summary="review ended without asking for changes")
            if not written.changed:  # the default branch's `.fact/` is valid as it is
                await self._activate(connection)
                return None
        shipped = await self.ship()
        if shipped.state != "merged":
            return RunResult(outcome=RunOutcome.STOPPED, summary="the onboarding PR was closed without merging")
        await self._activate(connection)
        return None

    async def _activate(self, connection: PendingGate) -> None:
        """Activate the project once `connect` is answered: a runner's first heartbeat, or a person's Connect later."""
        await connection.wait()
        await self.activate()

    def _subject(self) -> str:
        """Return the project being onboarded."""
        return self.input.subject or self.input.project

    async def _written(self, home: Home) -> ScaffoldResult | None:
        """Write the config, check it and ask for review; the `.fact/` diff, or None if review ended without a note."""
        choices = OnboardingChoices.stored(self.input.onboarding_choices)
        await seed_home(self, home)  # an empty home's first commit; any other is left as it is
        subject = self._subject()
        spec = ScaffoldInput(project=subject, home=home.home, default_branch=home.default_branch, choices=choices)
        written = await self.scaffold(spec)
        # the scaffold wrote into a repository with code (on a restart, the branch holds it already): fill it in
        fill = home.state == HomeState.NO_FACT or (home.state != HomeState.EMPTY and bool(written.written))
        note = ""
        checked = False
        while True:
            notes = await self._write(spec, written, note) if fill or note else ""
            await self.check()
            if not checked:
                tasks = choices.task_repository(home.home) if home.state in TEMPLATED else home.task_repository
                await self.setup(home, tasks)
                checked = True
            final = await self.scaffold(spec.model_copy(update={"diff_only": True}))
            details = {
                "summary": self._review_summary(final),
                "diff": final.diff,
                "written": written.written,
                "notes": notes,
                "card": REVIEW_CARD,
                "subject": subject,
            }
            # approving opens the PR, or activates the project when nothing changed
            first = "Open PR" if final.changed else "Activate project"
            answer = await self.gate(self.review, details, approve=first, decline="Request changes")
            if answer.decision == GateDecision.APPROVE:
                return final
            if not answer.note:
                return None
            note = answer.note

    async def _write(self, spec: ScaffoldInput, written: ScaffoldResult, note: str) -> str:
        """Run `write` on what the scaffold wrote (with the person's note from `review`, if any); return its notes."""
        files = "\n".join(f"- `{path}`" for path in written.written) or "- (none: the branch holds them already)"
        context = (
            f"Project `{spec.project}`, home repository `{spec.home}` (default branch `{spec.default_branch}`).\n\n"
            f"Files the scaffold wrote in `.fact/` in this run:\n\n{files}"
        )
        if note:
            context += f"\n\n## A person reviewed what you wrote and asked for changes\n\n{note}"
        result: AgentResult = await self.write(context)
        notes = result.step.outputs.get("notes")
        return notes if isinstance(notes, str) else result.summary

    @staticmethod
    def _review_summary(written: ScaffoldResult) -> str:
        if not written.changed:
            return "The config on your default branch passes the check as it is: nothing needs to change."
        return "Review the config fact wrote for this project. Nothing is on your default branch yet."
