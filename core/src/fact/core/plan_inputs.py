"""
The inputs and results of a planning session's commit: its work branches pushed, then each one's PR merged.

The branches are pushed by `land_plan`; each PR is opened and checked by `open_plan_pr`, squash-merged by `merge_plan_pr`.

Small, frozen and JSON-serializable; the activities are named in `fact.core.activity_contract`.
"""

from fact.core.types import PRRef, RepoCheckout, WorkspaceHandle
from pydantic import BaseModel, ConfigDict, Field


class _Input(BaseModel):
    model_config = ConfigDict(frozen=True)


class LandPlanInput(_Input):
    """
    Push a planning session's work branches for its commit's PRs: the first part of its commit (`land_plan`).

    Every clone of `repos` commits what it holds, fetches its default branch and merges it into the work branch
    (`handle.branches`); a conflict pushes nothing of any repository. Then each work branch that adds something to its
    default branch is pushed, fast-forward only, never forced; one that adds nothing is deleted on the remote. What
    the work changes is checked later, from GitHub's list of its PR's files (`open_plan_pr`), never here.
    `attempt` is the attempt of stage `land` it records.
    """

    run_id: str
    handle: WorkspaceHandle
    repos: list[RepoCheckout]
    attempt: int = 1


class LandPlanResult(_Input):
    """
    What `land_plan` did: `pushed` (full name -> the work branch's head fact pushed), the repositories to open PRs in.

    `branches`: full name -> the work branch pushed. `conflict`: a merge stopped on a conflict, by repository and its
    files, left in progress for the agent; nothing was pushed. `problem` says what stopped it, for the conversation;
    None when the branches were pushed.
    """

    pushed: dict[str, str] = Field(default_factory=dict)
    branches: dict[str, str] = Field(default_factory=dict)
    conflict: dict[str, list[str]] = Field(default_factory=dict)
    problem: str | None = None


class OpenPlanPRInput(_Input):
    """
    Open (or reuse) the PR of a planning session's work branch and check its files (`open_plan_pr`, control zone).

    The PR's files are read from GitHub's list, never from the workspace: a path no glob of `planning_paths` matches
    (`fact.core.project_config.planning_path_allowed`) refuses it. The PR's head on GitHub must be `head_sha`, the
    commit `land_plan` pushed. `attempt` is the attempt of stage `plan_pr` it records.
    """

    run_id: str
    repo: str  # full name
    branch: str  # the work branch, the PR's head
    head_sha: str  # what `land_plan` pushed
    title: str
    body: str
    planning_paths: list[str] = Field(default_factory=list)
    attempt: int = 1


class OpenPlanPRResult(_Input):
    """The PR, at the head its files were checked at (`pr.head_sha`); `outside`: the files refused; `problem`: why."""

    pr: PRRef | None = None
    outside: list[str] = Field(default_factory=list)
    problem: str | None = None


class MergePlanPRInput(_Input):
    """
    Squash-merge a planning PR as one commit `title`, only at `pr.head_sha`, then delete its branch (`merge_plan_pr`).

    `attempt` is the attempt of stage `merge_plan` it records.
    """

    run_id: str
    pr: PRRef
    branch: str
    title: str
    attempt: int = 1


class MergePlanPRResult(_Input):
    """The commit the default branch got (`merged`), or why GitHub refused the merge (`problem`)."""

    merged: str | None = None
    problem: str | None = None
