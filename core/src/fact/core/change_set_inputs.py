"""
The inputs and results of the change set's activities: describe, open, update, label, the polls of the wait for CI, logs.

The logs are the failed jobs' whole logs a CI fix reads in its workspace (`write_ci_logs`). With the classification of
the change set's PRs and their merge.
"""

from datetime import datetime
from typing import Literal

from fact.core.activity_inputs import CheckResult, CriterionResult
from fact.core.classification import Classification
from fact.core.types import BranchHead, MergeMethod, PRRef, RepoCheckout, StepResult, Task, WorkspaceHandle
from pydantic import BaseModel, ConfigDict, Field

# how `merge_change_set` ended: `out_of_date` when GitHub refused because the branch conflicts with or is behind its
# base (`mergeable_state` `dirty` or `behind`), which a merge of the base fixes; `refused` for anything else
MergeResult = Literal["merged", "out_of_date", "refused"]


class _Input(BaseModel):
    model_config = ConfigDict(frozen=True)


class PRDescription(_Input):
    """A PR's title and body, as the `describe` slot wrote them; the framework adds its footer to the body."""

    title: str
    body: str


class ChangeSetFacts(_Input):
    """What a PR description is written from: the run's data and what its agents answered (a `describe` input)."""

    repo: RepoCheckout  # the repository the PR is opened in
    task: Task
    title: str
    summary: str
    check_results: list[CheckResult] = Field(default_factory=list)
    criteria: list[CriterionResult] = Field(default_factory=list)  # from the review; empty: the task's plain list
    assumptions: list[str] = Field(default_factory=list)  # the agent sessions' `assumptions`
    spec_ambiguous: bool = False  # an agent session found the spec ambiguous


class DescribeChangeSetInput(ChangeSetFacts):
    """The default `describe` slot's input: the facts, and the workspace whose PR template fills them."""

    run_id: str
    handle: WorkspaceHandle
    home_repo: str | None = None  # full name in `handle.repos` holding `.fact/templates/`; None: the first


class OpenChangeSetInput(_Input):
    run_id: str
    task: Task
    handle: WorkspaceHandle  # only its repository names: the PR reads the pushed branch from GitHub
    branch: str  # the branch `push_branch` pushed
    title: str  # from the `describe` slot
    body: str  # from the `describe` slot; the framework adds `## Review` (once classified) and its footer
    classification: Classification | None = None  # once classified: the PR description's `## Review` section
    run_url: str = ""
    attempt: int = 1  # of stage `open_pr`: a CI fix pushes and updates the PR again as the next attempt
    repo: str | None = None  # the repository to open it in; None: the workspace's only one
    closes: bool = True  # merging it does the task (`Closes owner/repo#12`); False: it only links it


class UpdateChangeSetInput(_Input):
    """Give each PR the change set's title and description, with no push: its text changed, not its commits."""

    run_id: str
    change_set: OpenChangeSetInput
    prs: list[PRRef]
    step_id: str | None = None  # the step that described the change, which the update is part of; None: it has no row


class UpdateChangeSetResult(_Input):
    """What the update did besides: `warning` says a secret was scrubbed from the text, for the step it is part of."""

    warning: str | None = None


class LabelChangeSetInput(_Input):
    """Label each PR with its classification and re-render its description, `## Review` included."""

    run_id: str
    change_set: OpenChangeSetInput  # with `classification` set
    prs: list[PRRef]
    stage_id: str = "label_prs"
    attempt: int = 1


class WaitForCIInput(_Input):
    """One poll of the wait for CI on a PR's head; the workflow sleeps on a timer between polls."""

    run_id: str
    stage_id: str
    attempt: int
    pr: PRRef  # CI is read for `pr.head_sha`, the branch's head `open_change_set` read after the push
    started_at: datetime  # workflow time the wait started: the step's start
    poll: int = 1  # this poll's number in the wait; the first opens the step
    waited_s: float = 0.0  # since `started_at`, in workflow time
    done_before: bool = False  # every check was complete at the previous poll
    timeout_s: float = 3600.0  # give up waiting for checks still running after this long
    no_checks_grace_s: float = 300.0  # no check or status at all after this long: the repository has no CI
    own_heads: list[str] = Field(default_factory=list)  # the run's own commits: a PR head outside them was taken over
    # Actions jobs (their check runs' ids) re-run before this wait: still listed until the new attempt's appear, they
    # count as pending, so the wait never ends on the old failure
    rerun_jobs: list[int] = Field(default_factory=list)


class CIPoll(_Input):
    """What one poll saw: the step's result once the wait is over, else whether every check was complete."""

    result: StepResult | None = None
    done: bool = False
    head: BranchHead | None = None  # the PR's head as this poll read it (None: not read), its author if not own


class CILogsInput(_Input):
    """The whole logs of a CI fix's failed jobs (artifact keys, `failures[].log_ref`), to write in the run's workspace."""

    run_id: str
    handle: WorkspaceHandle
    logs: list[str]


class MergeChangeSetInput(_Input):
    run_id: str
    prs: list[PRRef]  # merged in this order, each only at its `head_sha`
    method: MergeMethod = "squash"  # the `ChangeSet` step's `merge_method`
    stage_id: str = "merge"
    attempt: int = 1  # each merge the run asks for is a new attempt; a Temporal retry of the activity is not


class ClassifySignalsInput(_Input):
    """The change set to classify: the files of each of its PRs, as GitHub lists them."""

    run_id: str
    project: str  # the project whose `.fact/project.yaml` (in its registered checkout) holds the task source
    task_key: str
    prs: list[PRRef]
    # the `ChangeSet` step's `classify` globs (`fact.core.classification.ClassifyRules`)
    schema_paths: list[str] = Field(default_factory=list)
    api_paths: list[str] = Field(default_factory=list)
    always_review_paths: list[str] = Field(default_factory=list)
    review_before_merge_paths: list[str] = Field(default_factory=list)
