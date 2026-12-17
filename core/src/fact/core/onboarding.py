"""
What the factory's `onboard` workflow reads, decides with and writes (`docs/spec/onboarding.md`, Onboarding a project).

- `Home`: what `detect` read of the subject's home repository on GitHub (`HomeState`).
- `OnboardingChoices`: New project's options, stored on the onboarding task (`MirroredTask.onboarding_choices`) and
  given to its runs (`RunInput.onboarding_choices`): the task source and the runner pool (how it merges and which
  agent it runs are the stock workflows' its project extends).
- `ScaffoldInput` and `ScaffoldResult`: the `scaffold` script's input and result (`fact.sdk.scaffold`), which writes
  `project.yaml` (`extends: stock`) and `repo.yaml` where `.fact/` lacks them and returns the `.fact/` diff the `review` gate shows (with `diff_only`, it
  writes nothing and returns the diff alone, after the agents changed the branch).
- The inputs of the control activities `detect_home`, `seed_home`, `activate_project` and `repository_setup`.
"""

from collections.abc import Mapping
from enum import StrEnum
from typing import Any, Literal

from fact.core.repository_setup_models import MergePolicy, RepositorySetup
from fact.core.types import PRRef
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
    EMPTY = "empty"  # no commit at all: the scaffold alone
    PR_OPEN = "pr_open"  # an earlier run's onboarding PR is still open: taken up again
    NO_FACT = "no_fact"  # no `.fact/project.yaml` on the default branch
    FACT = "fact"  # a `.fact/project.yaml` on the default branch: the check in the sandbox says whether it is valid


ENDING_STATES = frozenset({HomeState.UNREACHABLE, HomeState.ARCHIVED, HomeState.REGISTERED, HomeState.NO_PUSH})


TaskSourceChoice = Literal["github", "internal"]  # the home's GitHub issues, or fact's own tasks
# how the person's runner runs the pool: Docker on their machine, or on it without a sandbox; Connect a runner's
# `--type`, never written to `.fact/project.yaml` (a runner decides how it runs a pool)
RunnerPoolChoice = Literal["docker", "local"]
# choices New project asked before onboarding wrote `extends: stock` (13 Dec 2026): how the project merges and which
# agent it runs are the stock workflows' now; a task's stored choices may still hold them
RETIRED_CHOICES = frozenset({"merging", "harness"})
SCAFFOLD_POOL = "default"  # the one pool the scaffold declares, which onboarding connects a runner to


class OnboardingChoices(_Model):
    """
    New project's options, which `scaffold` writes where the home has no `.fact/project.yaml`.

    One repository per project: the home holds its `.fact/`, its code and, with `github`, its tasks. New project's
    request is refused a key it does not have; choices stored on a task are read with `stored`.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    task_source: TaskSourceChoice = "github"
    runner_pool: RunnerPoolChoice = "docker"

    @classmethod
    def stored(cls, data: Mapping[str, Any] | None) -> OnboardingChoices:
        """Return the choices stored on an onboarding task, those it no longer has (`RETIRED_CHOICES`) ignored."""
        return cls.model_validate({k: v for k, v in (data or {}).items() if k not in RETIRED_CHOICES})

    def task_repository(self, home: str) -> str | None:
        """Return the repository whose issues are the project's tasks: the home's with `github`, else None."""
        return home if self.task_source == "github" else None


class Home(_Model):
    """What `detect` read of the home repository; `reason` says it in a sentence, for the run's end or a gate."""

    state: HomeState
    reason: str
    home: str
    default_branch: str = "main"
    pr: PRRef | None = None  # the open onboarding PR (`pr_open`)
    registered: str | None = None  # the project registered with this home (`registered`)
    range_ok: bool = True  # `fact`: its `project.yaml` parses and its range includes this version
    task_repository: str | None = None  # `fact`: the repository whose issues its `project.yaml` names as the tasks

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
    """The `setup` stage: the checklist of the subject's home and the task source chosen for it."""

    run_id: str
    stage_id: str
    attempt: int
    home: str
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
    """What `scaffold` writes `.fact/` from: the project, its home and the person's choices."""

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
