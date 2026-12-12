"""
The inputs and results of the git activities in a run's workspace: push, checkpoint and sync with the base.

With the reads of what the clones hold: their heads, their changes, whether `.fact/` changed.

Small, frozen and JSON-serializable; the activities are named in `fact.core.activity_contract`.
"""

from fact.core.types import RepoCheckout, WorkspaceHandle
from pydantic import BaseModel, ConfigDict, Field


class _Input(BaseModel):
    model_config = ConfigDict(frozen=True)


class PushBranchInput(_Input):
    run_id: str
    handle: WorkspaceHandle
    repo: str  # full name, a key of `handle.repos`
    branch: str  # the branch the workspace checked out (`WorkspaceHandle.branches`); the only one this pushes
    default_branch: str  # never pushed
    attempt: int = 1  # of stage `push`: a CI fix or a review round pushes again as the next attempt


class CheckpointInput(_Input):
    """
    Push each repository's task branch that has commits the run has not pushed (`fact.worker.activities.checkpoint`).

    `repos` are the run's repositories (each pushed on the branch `handle.branches` names, never its default branch);
    `pushed_heads` every commit the run pushed so far. `attempt` is the attempt of stage `checkpoint` it records,
    when it pushes anything.

    `planning`: a planning run's checkpoint instead, which first commits what the clones hold, then pushes each work
    branch as above and records what it changes against the default branch (`outputs.changes`); nothing reaches the
    default branch before the session's commit (`LandPlanInput`).

    `allowed_paths`: the checkpoint of a step limited to these paths (`Agent(paths=...)`, globs matched whole,
    `fact.core.project_config.path_allowed`): before any push, a commit since `since` (full name -> the clone's head
    at the step's start) or an uncommitted or untracked file touching another path restores every clone to its head
    in `since` and pushes nothing (`CheckpointResult.outside`). Empty: no limit. With `planning` too (an AI edit's
    session, `.fact/**`): checked before the clones' changes are committed.

    `read_only`: the checkpoint of a step that may change no path at all (a `converse` session): as `allowed_paths`
    with none allowed, so any commit since `since` or any change to the clone's files is refused. With
    `since_trees` (full name -> the tree of the clone's files at the step's start, `worktree_states`) only what
    changed since that tree counts, and a refused clone gets those files back after its reset, so changes another
    step left uncommitted before it are kept. Not with `planning`.

    `wip`: the checkpoint of a step that ended without passing (`failed_error`, a stop, an interruption), this the
    message of the commit it first makes in each clone holding uncommitted work (tracked changes and untracked files
    `.gitignore` does not exclude), so that work is pushed too: `wip: <stage> #<attempt> ended <outcome>, uncommitted
    work`. Empty: commit nothing (a step that passed). Ignored with a limit (`allowed_paths`, `read_only`) or
    `planning`, and in a clone whose merge or rebase is stopped or whose head is not on its task branch.
    """

    run_id: str
    handle: WorkspaceHandle
    repos: list[RepoCheckout]
    pushed_heads: list[str] = Field(default_factory=list)
    attempt: int = 1
    planning: bool = False
    allowed_paths: list[str] = Field(default_factory=list)
    read_only: bool = False
    since: dict[str, str] = Field(default_factory=dict)
    since_trees: dict[str, str] = Field(default_factory=dict)
    wip: str = ""

    @property
    def limited(self) -> bool:
        """Whether the step's paths are limited: some paths only (`allowed_paths`), or none (`read_only`)."""
        return self.read_only or bool(self.allowed_paths)


class CheckpointResult(_Input):
    """
    What a checkpoint did: `pushed` (full name -> the commit pushed), empty when no repository had new commits.

    `recorded`: it recorded a `checkpoint` step. `foreign`: a repository's push was refused as not a fast-forward, the
    remote branch holding a commit this run did not push; it says which. `secret`: a repository's commits hold a secret
    the runner holds, so fact refused to push them (`fact.worker.push_check`); it says where, never the value. Either
    ends the run `needs_human`. `warning`: another push failure, after the
    retries, which leaves the run going. `dirty`: the repositories whose clone holds changes no commit has (staged,
    unstaged or untracked), which a teardown would lose. `wip`: the repositories whose pushed head (full name -> its
    SHA) is a commit of the uncommitted work `CheckpointInput.wip` asked for.

    A planning checkpoint only: `conflict` says which repository still has the merge of a commit (`land_plan`)
    stopped on a conflict in its clone, for the agent to resolve (nothing of that repository was pushed).

    With `allowed_paths` or `read_only`: `outside` lists, per repository, the paths outside them the step touched; non-empty, every
    clone was restored to its head at the step's start, nothing was pushed and `refused` says so.
    """

    pushed: dict[str, str] = Field(default_factory=dict)
    recorded: bool = False
    foreign: str | None = None
    secret: str | None = None
    warning: str | None = None
    refused: str | None = None
    conflict: str | None = None
    dirty: list[str] = Field(default_factory=list)
    outside: dict[str, list[str]] = Field(default_factory=dict)
    wip: dict[str, str] = Field(default_factory=dict)


class WorkspaceChangedInput(_Input):
    """
    Whether the run has a change (`workspace_changed`), in any clone of `repos`.

    A commit not on `origin/<default_branch>` (the PR's base; a resumed branch's commits count) or an uncommitted or
    untracked file.
    """

    handle: WorkspaceHandle
    repos: list[RepoCheckout]


class BranchHeadsInput(_Input):
    """
    Read the commit each clone of the workspace has checked out (`branch_heads`): a step's start, to restore it.

    The same input reads the tree of each clone's files as they are (`worktree_states`): uncommitted and untracked
    files included, ignored ones aside; a read-only step's start.
    """

    handle: WorkspaceHandle


class FactDirChangedInput(_Input):
    """Whether the change in clone `repo` touches `.fact/`: since its merge base with `origin/<default_branch>`."""

    handle: WorkspaceHandle
    repo: str  # full name, a key of `handle.repos`
    default_branch: str = "main"


class SyncBaseInput(_Input):
    run_id: str
    handle: WorkspaceHandle
    repos: list[RepoCheckout]  # each worktree in `handle.repos` merges `origin/<default_branch>` into its branch
    stage_id: str = "sync_base"
    attempt: int = 1
    verify_only: bool = False  # after a resolve session: conclude its merge, but never start a new one
