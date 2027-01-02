"""
The inputs and results of a planning session's commit: its work branches pushed, then each one's PR merged.

The branches are pushed by `land_plan`; each PR is opened and checked by `open_plan_pr`, squash-merged by
`merge_plan_pr` as soon as GitHub's rules allow it.

Small, frozen and JSON-serializable; the activities are named in `fact.core.activity_contract`.
"""

from datetime import datetime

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

    `fact_home`: the repository whose `.fact/` the chat may change. When its work branch does, the spec goes on a branch
    of its own without that folder's changes (`fact.core.tasks.spec_branch`), the one pushed for the plan's PR, and the
    work branch is pushed too and stays, for the PR of the `.fact/` change.
    """

    run_id: str
    handle: WorkspaceHandle
    repos: list[RepoCheckout]
    fact_home: str | None = None
    attempt: int = 1


class LandPlanResult(_Input):
    """
    What `land_plan` did: `pushed` (full name -> the work branch's head fact pushed), the repositories to open PRs in.

    `branches`: full name -> the branch pushed. `fact_head`: the head of the home's work branch, pushed and kept for the
    PR of its `.fact/` change; None when it changes none. `conflict`: a merge stopped on a conflict, by repository and its
    files, left in progress for the agent; nothing was pushed. `problem` says what stopped it, for the conversation;
    None when the branches were pushed.
    """

    pushed: dict[str, str] = Field(default_factory=dict)
    branches: dict[str, str] = Field(default_factory=dict)
    fact_head: str | None = None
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
    One poll of a planning PR's merge (`merge_plan_pr`): squash-merge it as soon as GitHub's rules allow it.

    It merges as one commit `title`, with `message` as its body, only at `pr.head_sha`, then deletes its branch. While
    GitHub's rules hold it (required checks, reviews), the poll says what it waits on and the workflow polls again,
    `poll` counting from 1 since `started_at`, `waited_s` into the wait: past `timeout_s` it gives up. `attempt` is the
    attempt of stage `merge_plan` it records, the same for every poll of one wait.
    """

    run_id: str
    pr: PRRef
    branch: str
    title: str
    message: str = ""
    attempt: int = 1
    poll: int = 1
    started_at: datetime | None = None
    waited_s: float = 0.0
    timeout_s: float = 3600.0


class MergePlanPRResult(_Input):
    """
    What a poll of the merge found: it merged, failed, waits, or the PR is behind its base.

    `merged`: the commit the default branch got. `problem`: why the merge failed. `waiting`: what GitHub's rules still
    wait for, so the workflow polls again. `behind`: the PR is behind the base branch or conflicts with it, so the default
    branch is merged into the work branch again before it can merge.
    """

    merged: str | None = None
    problem: str | None = None
    waiting: str | None = None
    behind: bool = False
