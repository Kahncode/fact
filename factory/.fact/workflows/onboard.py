"""
Onboard: take a repository in any state to an active project (`docs/spec/12-integrations.md`, Onboarding a project).

The run's subject is the project being onboarded; its workspace is light, the subject's home a worktree of the
runner's repository cache (filled blobless) on the factory's runner pool, in fact's stock light image on `docker`, with
no setup command and nothing of the repository executed in a factory process.

- `detect` reads GitHub: an unreachable, archived or read-only home, or one a project is registered with already,
  ends the run `needs_human` saying why; an open onboarding PR an earlier run left is waited on again (`ship` reuses
  it, nothing is written); otherwise the run starts from what is on the default branch.
- `configure` (a gate, for a home without `.fact/project.yaml`) takes the person's choices in its answer's `data`
  (`OnboardingChoices`), prefilled from `detect`; an empty home then gets its first commit (`seed_home`).
- `scaffold` (a `Script` in the sandbox, `fact-scaffold`) writes fact's template where `.fact/` lacks it, and
  `project.yaml` from this run's choices even where a restarted run's branch has one already.
- `check` (`Checks`) runs `fact-check .fact` as a `Script` in the sandbox, as this `.fact/` is not trusted yet; with no
  fix agent yet (`max_fixes=0`), a failing check asks at the `needs_human` gate (approve checks again, reject ends
  the run).
- `setup`: the repository setup checklist, a no-op until issue 230 fills it.
- `review` (a gate) shows the `.fact/` diff: approving opens the onboarding PR, or, when the default branch's `.fact/`
  needed no change, activates the project at once; rejecting ends the run `needs_human` (the `write` agent it is to
  loop back to comes next).
- `ship` (`ChangeSet(on_green="wait")`) opens the onboarding PR on the home and waits for it on GitHub; a closed PR
  ends the run `stopped`. Once it is merged, `activate` makes the project `active` and closes the task as completed.

Both scripts run fact's SDK from `main` with `uvx`, as a project's CI checks its `.fact/` (`fact.core.fact_check`).
"""

from fact.sdk import (
    Activate,
    ChangeSet,
    Checks,
    Detect,
    GateDecision,
    Home,
    HomeState,
    OnboardingChoices,
    PRDescription,
    RunOutcome,
    RunResult,
    ScaffoldInput,
    ScaffoldResult,
    Script,
    Stage,
    StepKind,
    Workflow,
    seed_home,
    workflow,
)

FACT_SDK = "fact-sdk @ git+https://github.com/Kahncode/fact@main#subdirectory=sdk"
UVX = ["uvx", "--python", "3.15", "--from", FACT_SDK]
CONFIGURED = (HomeState.EMPTY, HomeState.NO_FACT)  # a home without `project.yaml`: the person's choices write it
PR_TITLE = "chore(fact): onboard this repository onto fact"


async def no_ci_fix(change_set: object, run: object, context: str) -> bool:  # noqa: ARG001 - the slot's shape
    """Fix nothing (the `ci_fix` slot until onboarding's agents exist: no fix, so failing CI ends the run `needs_human`)."""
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
    configure = Stage("Configure the project", StepKind.GATE)
    scaffold = Script("Write the template", run=[*UVX, "fact-scaffold"], input=ScaffoldInput, output=ScaffoldResult)
    check = Checks(
        "Check .fact/", [], max_fixes=0, script=Script("Check .fact/", run=[*UVX, "fact-check", ".fact"], writes=False)
    )
    setup = Stage("Repository setup", StepKind.GITHUB)  # the setup checklist (issue 230): nothing yet
    review = Stage("Review .fact/", StepKind.GATE)
    ship = ChangeSet("Onboarding PR", ci_fix=no_ci_fix, max_ci_fixes=0, on_green="wait", describe=describe)
    activate = Activate("Activate the project")

    async def steps(self) -> RunResult | None:
        home = await self.detect()
        if home.ends:
            return RunResult(outcome=RunOutcome.NEEDS_HUMAN, summary=home.reason)
        if home.state == HomeState.FACT and not home.range_ok:  # until the fix agent moves the range
            return RunResult(outcome=RunOutcome.NEEDS_HUMAN, summary=home.reason)
        if home.state != HomeState.PR_OPEN:
            written = await self._written(home)
            if written is None:
                return RunResult(outcome=RunOutcome.NEEDS_HUMAN, summary="a person rejected the onboarding")
            if not written.changed:  # the default branch's `.fact/` is valid as it is
                await self.activate()
                return None
        shipped = await self.ship()
        if shipped.state != "merged":
            return RunResult(outcome=RunOutcome.STOPPED, summary="the onboarding PR was closed without merging")
        await self.activate()
        return None

    async def _written(self, home: Home) -> ScaffoldResult | None:
        """Configure, write the template, check it and ask for review; the result, or None if a person said no."""
        choices = home.choices
        if home.state in CONFIGURED:
            choices = await self._configured(home)
            if choices is None:
                return None
            await seed_home(self, home)
        subject = self.input.subject or self.input.project
        spec = ScaffoldInput(project=subject, home=home.home, default_branch=home.default_branch, choices=choices)
        written = await self.scaffold(spec)
        await self.check()
        details = {"summary": self._review_summary(written), "diff": written.diff, "written": written.written}
        answer = await self.gate(self.review, details)
        return written if answer.decision == GateDecision.APPROVE else None

    async def _configured(self, home: Home) -> OnboardingChoices | None:
        """Ask for the person's choices at `configure` until they are valid; None if they reject it."""
        problem = ""
        while True:
            summary = f"{home.reason} Choose the project's repositories, task source, runner pool, harness and model."
            details = {"summary": f"{problem}{summary}", "choices": home.choices.model_dump(mode="json")}
            answer = await self.gate(self.configure, details)
            if answer.decision != GateDecision.APPROVE:
                return None
            try:
                return OnboardingChoices.model_validate(answer.data or home.choices.model_dump(mode="json"))
            except ValueError as exc:
                problem = f"Those choices are not valid: {exc}. "

    @staticmethod
    def _review_summary(written: ScaffoldResult) -> str:
        if not written.changed:
            return "The default branch's .fact/ passes the check as it is. Approve to activate the project."
        return "Review what onboarding wrote in .fact/. Approve to open the onboarding PR, reject to end the run."
