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


class StepChangesInput(_Input):
    """
    The step whose change a checkpoint records (`CheckpointInput.changes`): its stage and attempt, the artifact's place.

    `since`: full name -> the clone's head at the step's start (`branch_heads`); a repository it does not name is left
    out.
    """

    stage_id: str
    attempt: int
    since: dict[str, str] = Field(default_factory=dict)


class StepChanges(_Input):
    """
    What a step's commits changed, in sum (`CheckpointResult.changes`); every file with its diff is in artifact `ref`.

    `ref` is `runs/<run>/<stage>/<attempt>/changes.json` (`fact.worker.step_changes`), the step's `changes_ref`.
    """

    files_changed: int
    lines_added: int
    lines_removed: int
    ref: str

    def summary(self) -> dict[str, int]:
        """Return the step's outputs that say it: the counts alone, never the diff."""
        return {
            "files_changed": self.files_changed,
            "lines_added": self.lines_added,
            "lines_removed": self.lines_removed,
        }


class CheckpointInput(_Input):
    """
    Push each repository's task branch that has commits the run has not pushed (`fact.worker.activities.push`).

    `repos` are the run's repositories (each pushed on the branch `handle.branches` names, never its default branch);
    `pushed_heads` every commit the run pushed so far. `attempt` is the attempt of stage `checkpoint` it records,
    when it pushes anything.

    `planning`: a planning run's checkpoint instead, which first commits what the clones hold, then pushes each work
    branch as above and records what it changes against the default branch (`outputs.changes`); nothing reaches the
    default branch before the session's commit (`LandPlanInput`).

    `allowed_paths`: the checkpoint of a step limited to these paths (`Agent(paths=...)`, globs matched whole,
    `fact.core.project_config.path_allowed`): before any push, a commit since `since` (full name -> the clone's head
    at the step's start) or an uncommitted or untracked file touching another path restores every clone to its head
    in `since` and pushes nothing (`CheckpointResult.outside`). Empty: no limit. With `planning` too (a chat's
    session, `.fact/**`): checked before the clones' changes are committed.

    `fact_home`: a chat's checkpoint, with `planning`: the repository whose `.fact/` it may change. Its spec changes are
    counted without that folder's (`CheckpointResult.work_files`), whose own state is `fact_tree`. With `chat_paths` its
    turns are limited, as with `allowed_paths`, to those (the planning paths) and to `.fact/**` of `fact_home`.

    `read_only`: the checkpoint of a step that may change no path at all (a `converse` session): as `allowed_paths`
    with none allowed, so any commit since `since` or any change to the clone's files is refused. With
    `since_trees` (full name -> the tree of the clone's files at the step's start, `worktree_states`) only what
    changed since that tree counts, and a refused clone gets those files back after its reset, so changes another
    step left uncommitted before it are kept. Not with `planning`.

    `wip`: the end checkpoint of a writing step, this the message of the commit it first makes in each clone holding
    uncommitted work (tracked changes and untracked files `.gitignore` does not exclude), so that work is pushed too
    and the next step starts from a clean tree: `wip: <stage> #<attempt> ended <outcome>, uncommitted work` for a step
    that ended without passing (`failed_error`, a stop, an interruption), `wip: <stage> #<attempt> passed with
    uncommitted work` for one that passed; before a long wait, `wip: <stage> #<attempt> before a wait, uncommitted
    work`. Empty: commit nothing. Ignored with a limit (`allowed_paths`, `read_only`) unless `before_wait`, with
    `planning`, and in a clone whose merge or rebase is stopped or whose head is not on its task branch.

    `changes`: the end checkpoint of a step that writes (`Agent`, `Script`): after any `wip` commit, it records what
    the step's commits changed since its start, each file with its diff, as the step's `changes.json` artifact
    (`StepChanges`). None: a long wait's checkpoint, a planning one, or a step limited to paths whose change it refused.

    `before_wait`: the checkpoint before a long wait, which must leave nothing in the clones (`fact.sdk.long_waits`).
    With a limit it refuses nothing: it undoes only what the step changed outside `allowed_paths` (with `read_only`,
    everything the step changed; `fact.worker.path_limit.undo_outside`), reported in `CheckpointResult.outside`, then
    commits the rest as `wip` (never ignored then) and pushes it.
    """

    run_id: str
    handle: WorkspaceHandle
    repos: list[RepoCheckout]
    pushed_heads: list[str] = Field(default_factory=list)
    attempt: int = 1
    planning: bool = False
    allowed_paths: list[str] = Field(default_factory=list)
    fact_home: str | None = None
    chat_paths: bool = False
    read_only: bool = False
    since: dict[str, str] = Field(default_factory=dict)
    since_trees: dict[str, str] = Field(default_factory=dict)
    wip: str = ""
    changes: StepChangesInput | None = None
    before_wait: bool = False

    @property
    def limited(self) -> bool:
        """Whether the step's paths are limited: some only (`allowed_paths`, `chat_paths`), or none (`read_only`)."""
        return self.read_only or self.chat_paths or bool(self.allowed_paths)


class CheckpointResult(_Input):
    """
    What a checkpoint did: `pushed` (full name -> the commit pushed), empty when no repository had new commits.

    `recorded`: it recorded a `checkpoint` step. `foreign`: a repository's push was refused as not a fast-forward, the
    remote branch holding a commit this run did not push; it says which. `secret`: a repository's commits hold a secret
    the runner holds, so fact refused to push them (`fact.worker.push_check`); it says where, never the value. Either
    ends the run `needs_human`. `too_large`: GitHub refused a repository's push for a file over its size limit, which no
    retry changes; it names the files, and ends the run `failed`, but for a planning run. `warning`: another push failure, after the
    retries, which leaves the run going. `dirty`: the repositories whose clone holds changes no commit has (staged,
    unstaged or untracked), which a teardown would lose. `wip`: the repositories whose pushed head (full name -> its
    SHA) is a commit of the uncommitted work `CheckpointInput.wip` asked for. `committed`: the repositories where it
    made that commit, pushed or not.

    A planning checkpoint only: `conflict` says which repository still has the merge of a commit (`land_plan`)
    stopped on a conflict in its clone, for the agent to resolve (nothing of that repository was pushed).

    With `allowed_paths` or `read_only`: `outside` lists, per repository, the paths outside them the step touched; non-empty, every
    clone was restored to its head at the step's start, nothing was pushed and `refused` says so. With `before_wait`,
    only those paths were undone, `refused` is None and the rest was committed and pushed.

    With `CheckpointInput.changes`: `changes` sums what the step's commits changed and names their artifact; None when
    they changed no file (no artifact is written) or git could not say.

    A planning checkpoint only: `work_files` is how many files the work branches change against their default branch
    (the Spec tab's), which a proposal then needs a commit subject for; None when not read.

    With `CheckpointInput.fact_home`: `fact_tree` is that clone's `.fact/`, as the git tree of its head (`deleted` without
    one), when the work branch changes it, "" when it does not; None when not read. The chat's check runs again once it
    differs from the one last checked.

    A planning checkpoint only: `heads` is each clone's head once it ended (full name -> SHA), which an `Interactive`
    step compares with its turn's start to skip its check after a turn that changed nothing; empty when not read.
    """

    pushed: dict[str, str] = Field(default_factory=dict)
    recorded: bool = False
    foreign: str | None = None
    secret: str | None = None
    too_large: str | None = None
    warning: str | None = None
    refused: str | None = None
    conflict: str | None = None
    dirty: list[str] = Field(default_factory=list)
    outside: dict[str, list[str]] = Field(default_factory=dict)
    wip: dict[str, str] = Field(default_factory=dict)
    committed: list[str] = Field(default_factory=list)
    changes: StepChanges | None = None
    heads: dict[str, str] = Field(default_factory=dict)
    work_files: int | None = None
    fact_tree: str | None = None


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
