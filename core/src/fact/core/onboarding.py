"""
What a new project's setup reads and writes (`docs/spec/onboarding.md`).

- `OnboardingChoices`: New project's options, stored on the project while it onboards (`Project.onboarding_choices`):
  the task source (how it merges and which agent it runs are the stock workflows' its project extends). The starter
  `project.yaml` of onboarding's prompt is written from them.
- `ScaffoldInput` and `ScaffoldResult`: the starter files' input (`fact.sdk.scaffold`, which onboarding's page and
  `fact-scaffold` write `project.yaml`, with `extends: stock`, and `repo.yaml` from) and the script's result.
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


class OnboardingChoices(_Model):
    """
    New project's options, which the starter `project.yaml` is written from where the home has none.

    One repository per project: the home holds its `.fact/`, its code and, with `github`, its tasks. New project's
    request is refused a key it does not have; choices stored on a project are read with `stored`.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    task_source: TaskSourceChoice = "github"

    @classmethod
    def stored(cls, data: Mapping[str, Any] | None) -> OnboardingChoices:
        """Return the choices stored on an onboarding project, those it no longer has (`RETIRED_CHOICES`) ignored."""
        return cls.model_validate({k: v for k, v in (data or {}).items() if k not in RETIRED_CHOICES})

    def task_repository(self, home: str) -> str | None:
        """Return the repository whose issues are the project's tasks: the home's with `github`, else None."""
        return home if self.task_source == "github" else None


class ScaffoldInput(_Model):
    """What `scaffold` writes `.fact/` from: the project, its home and the person's choices."""

    project: str
    home: str
    default_branch: str = "main"
    choices: OnboardingChoices = Field(default_factory=OnboardingChoices)
    fact_range: str | None = None  # the `fact` range `project.yaml` declares; None: the scaffold's own minor or newer


class ScaffoldResult(_Model):
    """The files `scaffold` wrote."""

    written: list[str] = Field(default_factory=list)
