"""
What the factory's `onboard` workflow reads, decides with and writes (`12-integrations.md`, Onboarding a project).

- `Home`: what `detect` read of the subject's home repository on GitHub (`HomeState`), with the choices it prefills.
- `OnboardingChoices`: a person's answer at `configure` (the gate answer's `data`): the project's other repositories,
  its task source, runner pool, default harness and model.
- `ScaffoldInput` and `ScaffoldResult`: the `scaffold` script's input and result (`fact.sdk.scaffold`), which writes
  fact's template where `.fact/` lacks it and returns the `.fact/` diff the `review` gate shows (with `diff_only`, it
  writes nothing and returns the diff alone, after the agents changed the branch).
- The inputs of the control activities `detect_home`, `seed_home`, `activate_project` and `repository_setup`.
"""

from enum import StrEnum

from fact.core.pools import DEFAULT_POOL
from fact.core.repository_setup import MergePolicy, RepositorySetup
from fact.core.types import DEFAULT_ROUTE, PRRef
from pydantic import BaseModel, ConfigDict, Field

DIFF_MAX_BYTES = 48 * 1024  # of the `.fact/` diff in the `review` gate's details


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True)


class HomeState(StrEnum):
    """What `detect` found: the first four end the run at `detect`; the others say where the run starts from."""

    UNREACHABLE = "unreachable"  # the App cannot reach the repository, or lacks the permissions fact needs
    ARCHIVED = "archived"
    REGISTERED = "registered"  # a project is registered with this home already
    NO_PUSH = "no_push"  # the App may not push to it (`contents: write`) or open PRs (`pull_requests: write`)
    EMPTY = "empty"  # no commit at all: the template alone
    PR_OPEN = "pr_open"  # an earlier run's onboarding PR is still open: taken up again
    NO_FACT = "no_fact"  # no `.fact/project.yaml` on the default branch
    FACT = "fact"  # a `.fact/project.yaml` on the default branch: the check in the sandbox says whether it is valid


ENDING_STATES = frozenset({HomeState.UNREACHABLE, HomeState.ARCHIVED, HomeState.REGISTERED, HomeState.NO_PUSH})


class RepoChoice(_Model):
    """A repository of the project besides its home."""

    full_name: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    role: str = Field(default="", max_length=50)


class OnboardingChoices(_Model):
    """A person's choices at `configure`, which `scaffold` writes into `.fact/project.yaml` where it has none."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    repositories: list[RepoChoice] = Field(default_factory=list)  # the other repositories, beside the home
    home_role: str = Field(default="app", max_length=50)
    task_source: str | None = None  # the GitHub repository whose issues are the tasks; None: internal tasks only
    runner_pool: str = DEFAULT_POOL
    harness: str = DEFAULT_ROUTE.harness
    model: str = DEFAULT_ROUTE.model


class Home(_Model):
    """What `detect` read of the home repository; `reason` says it in a sentence, for the run's end or a gate."""

    state: HomeState
    reason: str
    home: str
    default_branch: str = "main"
    pr: PRRef | None = None  # the open onboarding PR (`pr_open`)
    registered: str | None = None  # the project registered with this home (`registered`)
    range_ok: bool = True  # `fact`: its `project.yaml` parses and its range includes this version
    choices: OnboardingChoices = Field(default_factory=OnboardingChoices)  # prefilled for `configure`

    @property
    def ends(self) -> bool:
        return self.state in ENDING_STATES


class DetectHomeInput(_Model):
    run_id: str
    stage_id: str
    attempt: int
    project: str  # the subject, the project being onboarded
    home: str
    default_branch: str
    branch: str  # the onboarding task's branch, whose open PR an earlier run left


class SeedHomeInput(_Model):
    """Give an empty home its first commit (a README), so the onboarding branch has a base to open its PR on."""

    run_id: str
    home: str
    default_branch: str


class ActivateProjectInput(_Model):
    run_id: str
    stage_id: str
    attempt: int
    project: str  # the subject
    task_key: str  # the onboarding task, closed as completed once the project is active


class RepositorySetupInput(_Model):
    """The `setup` stage: the checklist of the subject's home and the repositories and task source chosen for it."""

    run_id: str
    stage_id: str
    attempt: int
    home: str
    repositories: list[str] = Field(default_factory=list)  # besides the home
    task_repository: str | None = None
    policy: MergePolicy = Field(default_factory=MergePolicy)


class RepositorySetupResult(_Model):
    """Each repository's checklist, the home first: advice for a person, never a reason to stop."""

    repositories: list[RepositorySetup] = Field(default_factory=list)


class Activated(_Model):
    project: str
    status: str
    refused: str = ""  # why the project could not be activated (it stays `onboarding`): the run ends `needs_human`


class ScaffoldInput(_Model):
    """What `scaffold` writes the template from: the project, its home and the person's choices."""

    project: str
    home: str
    default_branch: str = "main"
    choices: OnboardingChoices = Field(default_factory=OnboardingChoices)
    fact_range: str | None = None  # the `fact` range `project.yaml` declares; None: the scaffold's own minor
    # write nothing, only return the `.fact/` diff: what `review` shows once the agents changed the branch
    diff_only: bool = False


class ScaffoldResult(_Model):
    """The files `scaffold` wrote, and the `.fact/` diff against the default branch (cut to `DIFF_MAX_BYTES`)."""

    written: list[str] = Field(default_factory=list)
    diff: str = ""

    @property
    def changed(self) -> bool:
        """Whether the branch's `.fact/` differs from the default branch's: the change needs an onboarding PR."""
        return bool(self.diff.strip())
