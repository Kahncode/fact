"""
The `Checks` step type: run the checks in every repository, fix what fails, and ask a person once out of fixes.

```python
class Standard(Workflow):
    implement = Agent("Implement", prompt="implement")
    checks = Checks(["lint", "test"], fix=implement, max_fixes=3)
```

Each check is a stage of its own, its id the check's name (`lint`, `test`, and `fact_check`, skipped unless the change
touches `.fact/`), with its own attempts and status, looping back to `fix`'s stage. The loop is the declaration's: one fix
limit, and its settings in the workflow file, under the attribute's name (`checks`).

A call runs the loop from its three slots, each replaceable by passing a callable of the same shape:

- `run` (`run_checks`): run every check in every repository, one check after the other, a failure stopping none; return
  the failures. `lint` may fix what it can: what it changed is committed (`FIXES`) and pushed, so the next check runs on
  it and only what it could not fix goes to `fix`. When the change touches the home
  repository's `.fact/`, it also runs `fact_check` there: `fact.sdk.check` on it (`fact.core.fact_check`). The
  checks' results are kept for the PR description. A `Script` given as `script=Script(...)` (one stage, the
  declaration's, with the script's label) is the whole check instead: run in the run's runner, it fails the check unless it passes, so code a
  repository brings (a `.fact/` not merged yet) is checked in the sandbox, never in a factory process.
- `fix` (`fix_with_agent`): one fresh session at the `fix` agent's stage, with prompt `fix_prompt` and the failures
  as its context; it returns whether the session passed. A fix whose question a person stopped ends the run
  `needs_human`, and one whose activity failed (timed out, interrupted twice) ends it `failed`. Fixes never write the
  PR text. A call's `harness` (`await self.checks(harness=codex())`) is its fix sessions' for that call, over the
  `fix` agent's own; a slot of your own is workflow code and picks its own.
- `on_exhausted` (`ask_a_person`): once `max_fixes` fixes are spent (or a fix did not pass), the `needs_human` gate:
  it needs a `retry` (`HumanNeed`): Try again approves it, which sends the loop round again (its note goes to the next
  fix session); Stop stops the run; a rejected gate (through the API) ends it `needs_human`.
  The slot gets the failures and how many fixes ran, and returns the instructions to loop again with, or None to end
  the run.

A run without a change (`fact.sdk.changes`) runs none of them: the step is skipped and records nothing. A step that
checks what the workspace holds whatever changed (onboarding's check of a home's existing `.fact/`) declares
`needs_change=False`. `descriptions` replaces the framework's text saying what a check does, by its name.
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import FACT_DIR_CHANGED, SHELL_STEP
    from fact.core.activity_inputs import CheckResult
    from fact.core.enums import HumanNeed, RunEndCause, StepExecutor, StepOutcome
    from fact.core.fact_check import FACT_CHECK
    from fact.core.gate_details import GateDetails
    from fact.core.gates import GateDecision
    from fact.core.git_inputs import FactDirChangedInput, StepChangesInput
    from fact.core.harness_spec import Harness
    from fact.core.step_inputs import Check, ShellStepInput
    from fact.core.types import StepResult, WorkspaceHandle
    from fact.sdk.agent_results import session_failed
    from fact.sdk.asking import QUESTION_STAGE
    from fact.sdk.changes import skips_without_change
    from fact.sdk.check_stages import check_stages
    from fact.sdk.failures import failure_context
    from fact.sdk.needs import need_of
    from fact.sdk.outcomes import RunEnded, needs_human, stage_end, step_ended
    from fact.sdk.run_machine import HarnessChooser
    from fact.sdk.script import Script
    from fact.sdk.stages import ManifestStage
    from fact.sdk.step_defaults import activity_duration, resolve, timeout_s
    from fact.sdk.step_harnesses import call_harness
    from fact.sdk.steps import Agent, Step

if TYPE_CHECKING:
    from fact.sdk.run import Run

FIXES: dict[Check, str] = {"lint": "style: lint fixes"}  # the checks that may change files -> their commit's message
Failure = tuple[CheckResult, StepResult]
RunSlot = Callable[["Checks", "Run"], Awaitable[list[Failure]]]
FixSlot = Callable[["Checks", "Run", str], Awaitable[bool]]
ExhaustedSlot = Callable[["Checks", "Run", list[Failure], int], Awaitable[str | None]]


async def shell_step(run: Run, handle: WorkspaceHandle, stage_id: str, repo: str, check: Check) -> StepResult:
    """Run one check (or `setup`) in one repository of the workspace, as a step of `stage_id`."""
    limits = resolve(run.input.step_defaults).shell
    spec = ShellStepInput(
        run_id=run.input.run_id,
        stage_id=stage_id,
        attempt=run.next_attempt(stage_id),
        handle=handle,
        repo=repo,
        check=check,
        timeout_s=timeout_s(limits),
        commit_message=FIXES.get(check, ""),
    )
    result = await run.activity(SHELL_STEP, spec, StepResult, max_duration=activity_duration(limits))
    run.human.note_outcome(stage_id, spec.attempt, result.outcome)
    fixed_from = result.outputs.get("fixed_from")
    if isinstance(fixed_from, str):  # it committed its fixes: push them, and record them as the step's changes
        changes = StepChangesInput(stage_id=stage_id, attempt=spec.attempt, since={repo: fixed_from})
        await run.checkpoints.checkpoint(changes=changes)
        result = await run.checkpoints.record_changes(result)
    return result


async def fact_dir_changed(run: Run, handle: WorkspaceHandle, repo: str) -> bool:
    """Whether the run's change in `repo` touches `.fact/`, so its workflows are checked among the checks."""
    branch = next((r.default_branch for r in run.input.repos if r.full_name == repo), "main")
    spec = FactDirChangedInput(handle=handle, repo=repo, default_branch=branch)
    return await run.activity(FACT_DIR_CHANGED, spec, bool)


async def run_checks(checks: Checks, run: Run) -> list[Failure]:
    """Run every check in every repository (the default `run` slot); the run keeps the results for the PR."""
    await run.pool_holds.before_step()  # a paused pool holds the run here
    handle = await run.workspace()
    results: list[Failure] = []
    repos = list(handle.repos)
    planned: list[tuple[str, Check]] = [(repo, check) for check in checks.checks for repo in repos]
    home = run.input.home_repo if run.input.home_repo in repos else next(iter(repos), None)
    if home is not None and await fact_dir_changed(run, handle, home):
        planned.append((home, FACT_CHECK))
    for repo, check in planned:
        step = await shell_step(run, handle, check, repo, check)
        name = check if len(repos) == 1 else f"{check} ({repo})"
        results.append((CheckResult(name=name, outcome=step.outcome, summary=step.summary), step))
    run.check_results = [r for r, _ in results]
    return [(r, s) for r, s in results if r.outcome != StepOutcome.PASSED]


def run_script(script: Script[Any, Any]) -> RunSlot:
    """Return a `run` slot running `script` as the check: its step a failure unless it passed."""

    async def run(checks: Checks, run: Run) -> list[Failure]:
        _, step = await script.step(run, {})
        result = CheckResult(name=checks.id, outcome=step.outcome, summary=step.summary)
        run.check_results = [result]
        return [] if step.outcome == StepOutcome.PASSED else [(result, step)]

    return run


async def fix_with_agent(
    checks: Checks, run: Run, context: str, *, harness: Harness | HarnessChooser | None = None
) -> bool:
    """
    Run a fresh session at the `fix` agent's stage with `fix_prompt` (the default `fix` slot); True if it passed.

    `harness` is the `Checks` call's, over the `fix` agent's own.

    A fix a person stopped (they rejected its question), or whose activity failed, ends the run: asking the person
    again at the `needs_human` gate would ask what they already answered, and an error is no failing check.
    """
    fix = checks.fix
    if not isinstance(fix, Agent):
        return False
    try:
        fixed = await fix.session(run, context, prompt=checks.fix_prompt_on(run), pr_text=False, harness=harness)
    except ActivityError as exc:  # timed out, interrupted twice, or the step could not start
        raise RunEnded(step_ended(fix.id, session_failed(exc))) from exc
    if fix.ask and need_of(fixed.step) is not None:  # it asked, and the person stopped it instead of answering
        raise RunEnded(step_ended(fix.id, fixed.step))
    return fixed.passed  # an errored or over-budget session: another round would only spend more


def stuck(checks: Checks, failures: list[Failure], fixes: int) -> str:
    """Say which checks still fail, after how many fix sessions."""
    failing = ", ".join(c.name for c, _ in failures)
    sessions = "fix session" if fixes == 1 else "fix sessions"
    return f"{checks.id} still failing after {fixes} {sessions}: {failing}"


async def ask_a_person(checks: Checks, run: Run, failures: list[Failure], fixes: int) -> str | None:
    """Ask at the `needs_human` gate (the default `on_exhausted` slot): Try again loops with its note, a reject ends."""
    details = GateDetails(
        summary=f"{stuck(checks, failures, fixes)}.",
        human_need=HumanNeed.RETRY,
        stage=checks.failed_stage(failures),
    )
    answer = await run.human.gate(QUESTION_STAGE, details)
    if answer.decision != GateDecision.APPROVE:
        return None
    return answer.note or ""


class Checks(Step):
    """Lint, test or any other `.fact/repo.yaml` check, each its own stage, looped with fix sessions at the `fix` stage."""

    needs_workspace = True
    shares_stages = True  # two `Checks` of a workflow may run the same check

    def __init__(  # noqa: PLR0913 - the step's options and its slots, each a keyword
        self,
        checks: Sequence[Check] = (),
        *,
        fix: Agent[Any] | FixSlot | None = None,
        max_fixes: int = 3,
        fix_prompt: str = "fix_checks",
        run: RunSlot | None = None,
        on_exhausted: ExhaustedSlot | None = None,
        script: Script[Any, Any] | None = None,
        needs_change: bool = True,
        descriptions: Mapping[str, str] | None = None,
    ) -> None:
        label, description = (script.label, script.description) if script is not None else ("Checks", None)
        loops_to = fix if isinstance(fix, Agent) else None
        super().__init__(label, StepExecutor.SHELL, loops_to=loops_to, description=description)
        self.checks = tuple(checks)
        self.descriptions = dict(descriptions or {})  # by stage id, over the framework's
        self.fix = fix
        self.max_fixes = max_fixes
        self.fix_prompt = fix_prompt
        self.script = script
        self.needs_change = needs_change  # False: it checks what the workspace holds, a change or not
        self.run_slot: RunSlot = run_script(script) if script is not None else run or run_checks
        self.fix_slot: FixSlot = fix if fix is not None and not isinstance(fix, Agent) else fix_with_agent
        self.exhausted_slot: ExhaustedSlot = on_exhausted or ask_a_person
        self.asks = self.exhausted_slot is ask_a_person  # its gate is at stage `needs_human`, in the manifest

    def __set_name__(self, owner: type, name: str) -> None:
        """Take the attribute's name as the stage's id, and give it to a `Script` in the `run` slot."""
        super().__set_name__(owner, name)
        if self.script is not None:
            self.script.name_if_unnamed(name)

    @property
    def entry_id(self) -> str:
        """The first check's stage, where the loop starts; a `Script`'s is the declaration's own."""
        return self.checks[0] if self.checks and self.script is None else self.id

    def entries(self) -> list[ManifestStage]:
        """Return a stage per check and the framework's `fact_check`; a `Script`'s is the declaration's own."""
        (own,) = super().entries()
        return check_stages(own, () if self.script is not None else self.checks, self.descriptions)

    def failed_stage(self, failures: Sequence[Failure]) -> str:
        """Return the stage of the first failure: its check's (`lint`, or `lint (repo)` with several repositories)."""
        names = [check.name.split(" ", 1)[0] for check, _ in failures]
        own = {entry.id for entry in self.entries()}
        return next((name for name in names if name in own), self.entry_id)

    def max_fixes_on(self, run: Run) -> int:
        """Return the fix limit: the workflow file's `max_fixes` for this stage, else the declaration's."""
        limit = run.stage(self.id).max_fixes
        return self.max_fixes if limit is None else limit

    def fix_prompt_on(self, run: Run) -> str:
        """Return the fix prompt: the workflow file's `prompt` for this stage, else the declaration's."""
        return run.stage(self.id).prompt or self.fix_prompt

    async def run_on(self, run: Run, *, harness: Harness | HarnessChooser | None = None) -> list[CheckResult]:
        """
        Loop until every check passes, and return their results; a person who ends the loop ends the run.

        `harness` is this call's, for its fix sessions (the default `fix` slot), over the `fix` agent's own.

        A run without a change (`fact.sdk.changes`) has nothing to check: no check runs, and no result is returned,
        unless the step was declared `needs_change=False`.
        """
        if self.needs_change and await skips_without_change(run, self.id):
            run.check_results = []
            return []
        harness = call_harness(self, harness)
        instructions: str | None = ""
        while True:
            failures, fixes = await self._until_green(run, instructions or "", harness)
            if not failures:
                return list(run.check_results)
            instructions = await self.exhausted_slot(self, run, failures, fixes)
            if instructions is None:
                limit = self.max_fixes_on(run)
                cause = RunEndCause.OUT_OF_ATTEMPTS if fixes >= limit else RunEndCause.NOT_PASSED
                stage = self.failed_stage(failures)
                raise needs_human(stuck(self, failures, fixes), end=stage_end(run, stage, cause, limit))

    async def _until_green(
        self, run: Run, instructions: str, harness: Harness | HarnessChooser | None
    ) -> tuple[list[Failure], int]:
        """Run the checks, fixing up to `max_fixes` times; return the failures left (none once green) and the fixes."""
        failures: list[Failure] = []
        fixes = 0
        while True:
            failures = await self.run_slot(self, run)
            if not failures or fixes == self.max_fixes_on(run):
                break
            context = failure_context(failures)
            if instructions:
                context = f"{context}\n\n## A person asked to try again\n\n{instructions}"
            fixes += 1
            if not await self._fix(run, context, harness):
                break
        return failures, fixes

    async def _fix(self, run: Run, context: str, harness: Harness | HarnessChooser | None) -> bool:
        """Run the `fix` slot; the default one on the call's `harness`, a slot of the workflow's as it is."""
        if self.fix_slot is fix_with_agent:
            return await fix_with_agent(self, run, context, harness=harness)
        return await self.fix_slot(self, run, context)
