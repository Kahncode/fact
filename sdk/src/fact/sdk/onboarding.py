"""
The step types of the factory's `onboard` workflow (`docs/spec/12-integrations.md`, Onboarding a project).

```python
class Onboard(Workflow):
    detect = Detect("Detect the repository")
    activate = Activate("Activate the project")

    async def steps(self) -> RunResult | None:
        home = await self.detect()  # a `Home`: its state, why, the open PR and the prefilled choices
        ...
        await self.activate()
```

Both are control activities on the run's subject, the project being onboarded, and its home repository:

- `Detect` (`detect_home`) reads GitHub and the project registry and returns the home's `HomeState`; it never runs
  anything of the repository. Its step passes, or ends `needs_human` with the reason when the state ends the run.
- `SetupChecklist` (`repository_setup`) reads the repository setup checklist of the home and the repositories chosen
  for it (`docs/spec/12-integrations.md`, Repository setup) and records it on its step for the onboarding view. It is
  advice only: its step always passes, and a failed activity is logged and the run goes on.
- `Activate` (`activate_project`) asks the API to make the project `active` with the repositories its merged
  `.fact/project.yaml` names, closes the onboarding task as completed, and records the run's `project` output. When
  the API refuses it (a repository none of the project's admins administers: `Activated.refused`), the project stays
  `onboarding`, its step is `needs_human` and the run ends `needs_human` saying why.

`seed_home` gives an empty home its first commit, so the onboarding branch has a base to open its PR on.
"""

from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import ACTIVATE_PROJECT, DETECT_HOME, REPOSITORY_SETUP, SEED_HOME
    from fact.core.enums import OutputType, StepExecutor, StepOutcome
    from fact.core.onboarding import (
        Activated,
        ActivateProjectInput,
        DetectHomeInput,
        Home,
        HomeState,
        OnboardingChoices,
        RepositorySetupInput,
        RepositorySetupResult,
        SeedHomeInput,
    )
    from fact.core.types import RepoCheckout, RunOutput
    from fact.sdk.outcomes import needs_human
    from fact.sdk.steps import Step

if TYPE_CHECKING:
    from fact.sdk.base import FactWorkflow
    from fact.sdk.run import Run

PROJECT_KEY = "project"  # the key of the run's `project` output


def subject_home(run: Run) -> tuple[str, RepoCheckout]:
    """Return the project being onboarded (the run's subject) and its home repository's checkout."""
    project = run.input.subject or run.input.project
    repos = run.input.repos
    home = next((r for r in repos if r.full_name == run.input.home_repo), repos[0] if repos else None)
    if home is None:
        msg = f"the onboarding of {project} has no home repository in its workspace"
        raise RuntimeError(msg)
    return project, home


class Detect(Step):
    """Read the subject's home on GitHub: where the onboarding starts from, or why it ends (`Home`)."""

    def __init__(self, label: str = "Detect the repository") -> None:
        super().__init__(label, StepExecutor.GITHUB)

    async def run_on(self, run: Run) -> Home:
        project, home = subject_home(run)
        attempt = run.next_attempt(self.id)
        spec = DetectHomeInput(
            run_id=run.input.run_id,
            stage_id=self.id,
            attempt=attempt,
            project=project,
            home=home.full_name,
            default_branch=home.default_branch,
            branch=home.branch,
        )
        found = await run.activity(DETECT_HOME, spec, Home)
        run.human.note_outcome(self.id, attempt, StepOutcome.NEEDS_HUMAN if found.ends else StepOutcome.PASSED)
        return found


class SetupChecklist(Step):
    """Read each repository's setup checklist (`RepositorySetupResult`): advice for a person, never a reason to stop."""

    def __init__(self, label: str = "Repository setup") -> None:
        super().__init__(label, StepExecutor.GITHUB)

    async def run_on(self, run: Run, home: Home, choices: OnboardingChoices) -> RepositorySetupResult:
        attempt = run.next_attempt(self.id)
        spec = RepositorySetupInput(
            run_id=run.input.run_id,
            stage_id=self.id,
            attempt=attempt,
            home=home.home,
            repositories=[r.full_name for r in choices.repositories],
            task_repository=choices.task_source,
        )
        try:
            found = await run.activity(REPOSITORY_SETUP, spec, RepositorySetupResult)
        except ActivityError as exc:  # the checklist is advice: without it the run goes on
            workflow.logger.warning("repository setup checklist not read: %s", exc)
            return RepositorySetupResult()
        run.human.note_outcome(self.id, attempt, StepOutcome.PASSED)
        return found


class Activate(Step):
    """Make the subject `active` from its merged `.fact/`, close the onboarding task, record the `project` output."""

    def __init__(self, label: str = "Activate the project") -> None:
        super().__init__(label, StepExecutor.GITHUB)

    async def run_on(self, run: Run) -> None:
        project, _ = subject_home(run)
        attempt = run.next_attempt(self.id)
        spec = ActivateProjectInput(
            run_id=run.input.run_id, stage_id=self.id, attempt=attempt, project=project, task_key=run.input.task.key
        )
        activated = await run.activity(ACTIVATE_PROJECT, spec, Activated)
        if activated.refused:  # it lists a repository none of its admins administers: it stays `onboarding`
            run.human.note_outcome(self.id, attempt, StepOutcome.NEEDS_HUMAN)
            raise needs_human(activated.refused)
        run.human.note_outcome(self.id, attempt, StepOutcome.PASSED)
        output = RunOutput(
            output_type=OutputType.PROJECT, key=PROJECT_KEY, state=activated.status, data={"project": project}
        )
        await run.lifecycle.record_output(output)


async def seed_home(owner: FactWorkflow, home: Home) -> None:
    """Give an `empty` home its first commit (a README on its default branch); any other home is left as it is."""
    if home.state != HomeState.EMPTY:
        return
    run = owner.fact_run
    spec = SeedHomeInput(run_id=run.input.run_id, home=home.home, default_branch=home.default_branch)
    await run.activity(SEED_HOME, spec, type(None))
