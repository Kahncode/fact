"""
What classify decides for a change set, and what it decides from (`docs/spec/change-sets.md`, Classify).

`classify_signals` raises `ClassifySignal`s with no LLM; a read-only agent session rates risk, door and security; the
workflow combines them into a `Classification`, which labels the PRs and fills their `## Review` section. What it
decides by is the `ChangeSet` step's `classify` argument, a `ClassifyRules`. A classifier model may answer the same
questions beside the session (`ClassifierAnswer`): alone it decides nothing, but a change set both ask a review for
waits for a person whatever the step's `on_green` (`both_ask_for_review`).
"""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

# a reason to want a person's review that `classify_signals` finds with no LLM
SignalName = Literal[
    "schema_change", "api_change", "api_breaking", "always_review", "review_before_merge", "task_closed"
]
Risk = Literal["high", "low"]
Door = Literal["one_way", "two_way"]  # a one-way door is hard to undo
ReviewRoute = Literal["auto_merge", "human_review"]
Confidence = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]  # in one answer: 1 is certain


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
    # `.railway/**`; `always_review_paths` still merges under `merge_all`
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


class ClassifierRepo(_Model):
    """One repository of the change set a classifier rates: the change is `git diff <base>...<head>` in its clone."""

    full_name: str
    path: str  # the clone's folder in the run's workspace
    base: str  # the default branch as last fetched, `origin/main`
    head: str  # the PR's head commit


class ClassifierInput(_Model):
    """What a `ChangeSet`'s classifier gets as its input; the task is in its run context (`FACT_CONTEXT`)."""

    repos: list[ClassifierRepo]


class ClassifierAnswer(_Model):
    """
    What a classifier model answered about a change set, or why it gave no answer.

    Either `no_answer` says why there is none, or every question has its answer and that answer's probability.
    """

    model: str = ""  # the model asked; empty when the classifier never got to say
    risk: Risk | None = None
    risk_confidence: Confidence | None = None
    door: Door | None = None
    door_confidence: Confidence | None = None
    security_concern: bool | None = None
    security_confidence: Confidence | None = None
    no_answer: str = ""

    @model_validator(mode="after")
    def _whole(self) -> Self:
        answers = (self.risk, self.door, self.security_concern)
        confidences = (self.risk_confidence, self.door_confidence, self.security_confidence)
        if not self.no_answer and None in (*answers, *confidences):
            msg = "give every answer with its confidence, or say why in `no_answer`"
            raise ValueError(msg)
        return self


def asks_for_review(risk: Risk, door: Door, *, security_concern: bool) -> bool:
    """Whether these answers alone ask for a person's review, whoever gave them and whatever the rules' signals say."""
    return risk == "high" or door == "one_way" or security_concern


class Classification(_Model):
    """
    How a change set was classified: its route, every reason that forces a review, and what it was decided from.

    `risk` and `door` are None when the classify session gave no valid answer; `reasons` then says so. The confidences
    are the session's own estimates, None when it stated none. `classifier` is None without a configured classifier.
    """

    route: ReviewRoute
    reasons: list[str] = Field(default_factory=list)  # why `human_review`; empty for `auto_merge`
    signals: list[ClassifySignal] = Field(default_factory=list)
    risk: Risk | None = None
    risk_reason: str = ""
    risk_confidence: Confidence | None = None
    door: Door | None = None
    door_reason: str = ""
    door_confidence: Confidence | None = None
    security_findings: list[SecurityFinding] = Field(default_factory=list)
    security_confidence: Confidence | None = None  # in there being a security problem, or none
    classifier: ClassifierAnswer | None = None  # beside the session's answers; the route is decided without it


def both_ask_for_review(classification: Classification) -> bool:
    """Whether the classify session and the classifier each ask for a review by their own answers, signals aside."""
    session, classifier = classification, classification.classifier
    if session.risk is None or session.door is None or classifier is None:
        return False
    if classifier.risk is None or classifier.door is None:
        return False
    return asks_for_review(
        session.risk, session.door, security_concern=bool(session.security_findings)
    ) and asks_for_review(classifier.risk, classifier.door, security_concern=bool(classifier.security_concern))
