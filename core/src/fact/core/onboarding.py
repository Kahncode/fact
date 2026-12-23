"""
What a new project's setup reads and writes (`docs/spec/onboarding.md`).

- `OnboardingChoices`: New project's options, stored on the project's setup task (`MirroredTask.onboarding_choices`),
  with the project it sets up (`onboarded_project`), and given to its runs (`RunInput.onboarding_choices`): the task
  source (how it merges and which agent it runs are the stock
  workflows' its project extends).
- `ScaffoldInput` and `ScaffoldResult`: the `scaffold` script's input and result (`fact.sdk.scaffold`), which writes
  `project.yaml` (`extends: stock`) and `repo.yaml` where `.fact/` lacks them.
- `SeedHomeInput`: the input of the control activity `seed_home`.
"""

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True)


TaskSourceChoice = Literal["github", "internal"]  # the home's GitHub issues, or fact's own tasks
# choices New project no longer asks, which a task's stored choices may still hold: how the project merges and which
# agent it runs are the stock workflows' (13 Dec 2026); how a machine runs the pool is asked by `fact runner join`
RETIRED_CHOICES = frozenset({"merging", "harness", "runner_pool"})
SCAFFOLD_POOL = "default"  # the one pool the scaffold declares, which onboarding connects a runner to
# the project a setup task sets up, stored beside its choices (`MirroredTask.onboarding_choices`): it is a task of the
# factory project's, run on the factory's pool, as the project has no runner yet
ONBOARDED_PROJECT = "project"


class OnboardingChoices(_Model):
    """
    New project's options, which `scaffold` writes where the home has no `.fact/project.yaml`.

    One repository per project: the home holds its `.fact/`, its code and, with `github`, its tasks. New project's
    request is refused a key it does not have; choices stored on a task are read with `stored`.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    task_source: TaskSourceChoice = "github"

    @classmethod
    def stored(cls, data: Mapping[str, Any] | None) -> OnboardingChoices:
        """Return the choices stored on an onboarding task, its project and those it no longer has ignored."""
        ignored = {*RETIRED_CHOICES, ONBOARDED_PROJECT}
        return cls.model_validate({k: v for k, v in (data or {}).items() if k not in ignored})

    def task_repository(self, home: str) -> str | None:
        """Return the repository whose issues are the project's tasks: the home's with `github`, else None."""
        return home if self.task_source == "github" else None


def onboarded_project(data: Mapping[str, Any] | None) -> str | None:
    """Return the project a setup task sets up, from its stored choices; None for no setup task's."""
    value = (data or {}).get(ONBOARDED_PROJECT)
    return value if isinstance(value, str) and value else None


class SeedHomeInput(_Model):
    """Give an empty home its first commit (a README), so the onboarding branch has a base to open its PR on."""

    run_id: str
    home: str
    default_branch: str


class ScaffoldInput(_Model):
    """What `scaffold` writes `.fact/` from: the project, its home and the person's choices."""

    project: str
    home: str
    default_branch: str = "main"
    choices: OnboardingChoices = Field(default_factory=OnboardingChoices)
    fact_range: str | None = None  # the `fact` range `project.yaml` declares; None: the scaffold's own minor


class ScaffoldResult(_Model):
    """The files `scaffold` wrote."""

    written: list[str] = Field(default_factory=list)
