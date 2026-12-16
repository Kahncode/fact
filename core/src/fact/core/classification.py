"""
What classify decides for a change set, and what it decides from (`docs/spec/change-sets.md`, Classify).

`classify_signals` raises `ClassifySignal`s with no LLM; a read-only agent session rates risk, door and security; the
workflow combines them into a `Classification`, which labels the PRs and fills their `## Review` section. What it
decides by is the `ChangeSet` step's `classify` argument, a `ClassifyRules`.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# a reason to want a person's review that `classify_signals` finds with no LLM
SignalName = Literal[
    "schema_change", "api_change", "api_breaking", "always_review", "review_before_merge", "task_closed"
]
Risk = Literal["high", "low"]
Door = Literal["one_way", "two_way"]  # a one-way door is hard to undo
ReviewRoute = Literal["auto_merge", "human_review"]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True)


class ClassifyRules(_Model):
    """
    A `ChangeSet`'s classify rules.

    Path globs (repository-relative, `**` spans folders) whose change raises a signal with no LLM, and whether an
    ambiguous spec forces a review. A change to `review_before_merge_paths` is never merged before a person reviews
    it, whatever the step's `on_green`.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_paths: list[str] = Field(default_factory=list)  # database schema: migrations, models
    api_paths: list[str] = Field(default_factory=list)  # the published API surface, such as an OpenAPI snapshot
    always_review_paths: list[str] = Field(default_factory=list)  # never merged without a person: `.github/**`
    review_spec_ambiguous: bool = True  # a change whose implementation found the spec ambiguous needs a person
    # wait for a person before they merge, even under `on_green="merge_all"`: the deploy's own code, such as
    # `.railway/**`; `always_review_paths` still merges under `merge_all`, with a comment after the merge
    review_before_merge_paths: list[str] = Field(default_factory=list)


class ClassifyPaths(_Model):
    """
    A project's own classify paths, `classify:` in its `.fact/project.yaml`.

    `ChangeSet` adds them to its step's `ClassifyRules` (both apply), so a workflow shared by several projects names
    no path of its own. The run carries them (`RunInput.classify`); workflow code never reads the file.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    always_review_paths: list[str] = Field(default_factory=list)  # as `ClassifyRules.always_review_paths`
    review_before_merge_paths: list[str] = Field(default_factory=list)  # as `ClassifyRules.review_before_merge_paths`


def with_project_paths(rules: ClassifyRules, paths: ClassifyPaths) -> ClassifyRules:
    """Return `rules` with the project's `paths` added to its own, each glob once, the step's first."""
    if not paths.always_review_paths and not paths.review_before_merge_paths:
        return rules
    return rules.model_copy(
        update={
            "always_review_paths": _union(rules.always_review_paths, paths.always_review_paths),
            "review_before_merge_paths": _union(rules.review_before_merge_paths, paths.review_before_merge_paths),
        }
    )


def _union(first: list[str], second: list[str]) -> list[str]:
    return list(dict.fromkeys([*first, *second]))


class ChangedPath(_Model):
    repo: str  # full name, a key of the workspace's repositories
    path: str  # relative to the repository, with `/`


class ClassifySignal(_Model):
    """A signal `classify_signals` raised, with the changed paths that raised it (none for `task_closed`)."""

    name: SignalName
    paths: list[ChangedPath] = Field(default_factory=list)


class SecurityFinding(_Model):
    """A security problem the classify session found in the change."""

    file: str = ""
    line: int | None = None
    message: str  # what is wrong and why it matters


class Classification(_Model):
    """
    How a change set was classified: its route, every reason that forces a review, and what it was decided from.

    `risk` and `door` are None when the classify session gave no valid answer; `reasons` then says so.
    """

    route: ReviewRoute
    reasons: list[str] = Field(default_factory=list)  # why `human_review`; empty for `auto_merge`
    signals: list[ClassifySignal] = Field(default_factory=list)
    risk: Risk | None = None
    risk_reason: str = ""
    door: Door | None = None
    door_reason: str = ""
    security_findings: list[SecurityFinding] = Field(default_factory=list)
