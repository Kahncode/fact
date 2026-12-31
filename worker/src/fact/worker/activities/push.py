"""
`push_branch`: push the run's branch from its clone, as a `shell` step in stage `push`, in the `workspace` zone.

`checkpoint`: at the end of a step that writes, push each clone's task branch holding commits the run has not pushed,
with the same mechanics, as a `shell` step in stage `checkpoint`; with nothing to push it records no step. A clone has
new commits when its head is not among the run's pushed heads, not the remote task branch's last known head
(`origin/<branch>`) and not already on `origin/<default branch>`: a session that committed nothing pushes nothing. A
retry pushes again every head the run has not recorded, so a repository an earlier attempt pushed is reported too. A
push the remote refuses as not a fast-forward is a foreign push: reported as `foreign`, never retried; so is a push fact
refuses because its commits hold a secret the runner holds (`secret`, `fact.worker.push_check`), the commits kept in the
clone, and `push_branch` fails with `PUSH_SECRET_REFUSED` then, its step `needs_human`. A push
GitHub refuses for a file over its size limit is never retried either (`too_large`; `push_branch` fails for good). Any other
failure is retried by the activity's policy; the last attempt reports it as a `warning` on the step instead of failing.
Every checkpoint also reports the clones with uncommitted changes (`dirty`, from `git status --porcelain`): before a
long wait, one left so ends the run, as its teardown would lose them.

The end checkpoint of every writing step (`CheckpointInput.wip`, its message `wip: <stage> #<attempt> ended
<outcome>, uncommitted work` for a step that did not pass, `wip: <stage> #<attempt> passed with uncommitted work` for
one that did) first commits what each clone holds uncommitted, tracked changes and the untracked files `.gitignore`
does not exclude, as one commit authored like the clone's others, then pushes as above, secret check included, so the
next step starts from a clean tree; `committed` reports the repositories it committed in, `wip` those whose pushed head
is such a commit. Never under a path limit, whose refusal and reset come first, nor in a clone with a merge or rebase
stopped or off its task branch. A file too large for GitHub is left out of the commit (`fact.worker.large_files`): the
step warns of it (a checkpoint with nothing to push records its step for that), and it does not make the clone `dirty`.

The end checkpoint of a writing step (`CheckpointInput.changes`) also records, after any `wip` commit and before
pushing, what the step's commits changed since its start, as its `changes.json` artifact (`fact.worker.step_changes`),
and returns the counts and the key in `changes`, for the step's row.

`workspace_changed`: whether the run has a change at all, a commit ahead of the PR's base or an uncommitted or
untracked file in any clone; without one, the steps that check, review or ship a change do nothing (`fact.sdk.changes`).

`checkpoint` with `allowed_paths` is the checkpoint of a step limited to those paths (`Agent(paths=...)`): before
anything else, a path the step touched outside them restores every clone to its start and pushes nothing
(`fact.worker.path_limit`); with every path allowed it goes on as above. With `read_only` (a `converse` session) no
path is allowed: any commit since the step's start or any uncommitted or untracked file is refused the same way.
Before a long wait (`before_wait`) a limit refuses nothing: only what the step changed outside it is undone
(`undo_outside`), and the rest is committed (`wip`) and pushed, so the workspace can go.
`worktree_states` reads where such a step starts beside `branch_heads`: the tree of each clone's files as they are, so
its checkpoint counts and undoes only what it changed, never what another step left uncommitted before it.

`checkpoint` with `planning` and `land_plan`, the push of a planning session's commit, are `PlanPushActivities`'
(`fact.worker.activities.plan_push`), which this class extends with the shared helpers.

The commands run through `Runner.exec` (`git_push.push_branch`), so with the `docker` pool the push happens inside the
run's container. It is the only command of a run given a write installation token (`contents` and `workflows`), limited to the run's
repositories, asked of the API for the run (`fact.worker.run_github`), in its environment alone, and revoked as soon as
the push ends (`PlanPushActivities._push_token`). `open_change_set` then opens or updates the PR from what GitHub holds.
"""

from fact.core.activity_contract import (
    BRANCH_HEADS,
    CHECKPOINT,
    PUSH_BRANCH,
    PUSH_SECRET_REFUSED,
    WORKSPACE_CHANGED,
    WORKTREE_STATES,
)
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.git_inputs import (
    BranchHeadsInput,
    CheckpointInput,
    CheckpointResult,
    PushBranchInput,
    WorkspaceChangedInput,
)
from fact.worker.activities.plan_push import CHECKPOINT_STAGE, PlanPushActivities
from fact.worker.activities.push_common import Branch, last_attempt, push_checkpoint_branch
from fact.worker.git_push import ahead_of_default, push_branch
from fact.worker.large_files import LargeFile, left_out_warning
from fact.worker.path_limit import refuse_outside, undo_outside, worktree_states
from fact.worker.plan_land import commit_pending, stopped_merge
from fact.worker.push_errors import PushError, PushRefusedError, PushSecretError, PushTooLargeError
from fact.worker.reporting import StepContext
from fact.worker.runners.base import RunnerError
from fact.worker.step_changes import record_changes
from fact.worker.workspace_git import WorkspaceGit, branch_heads
from temporalio import activity
from temporalio.exceptions import ApplicationError

PUSH_STAGE = "push"


class PushActivities(PlanPushActivities):
    """Without `github` the push gets no token: only a remote needing none (a local bare repository) takes it."""

    @activity.defn(name=PUSH_BRANCH)
    async def push_branch(self, spec: PushBranchInput) -> str:
        """Push `spec.branch`, LFS objects first and without pre-push hooks; return the commit pushed."""
        worktree = spec.handle.repos.get(spec.repo)
        if worktree is None:
            msg = f"repository {spec.repo!r} is not in the workspace"
            raise ApplicationError(msg, non_retryable=True)
        inputs = {"repo": spec.repo, "branch": spec.branch}
        refused: PushSecretError | None = None
        sha = ""
        async with (
            self._reporter.step(spec.run_id, PUSH_STAGE, StepExecutor.SHELL, spec.attempt, inputs=inputs) as step,
            self._push_token(spec.run_id, list(spec.handle.repos), step) as token,
        ):
            git = WorkspaceGit(self._runner, spec.handle, worktree)
            held = self._run_held(spec.run_id)
            found = step.pushed_secrets.extend
            try:
                sha = await push_branch(
                    git,
                    spec.branch,
                    url=self._runner.remote_url(spec.repo),
                    default_branch=spec.default_branch,
                    token=token,
                    log=step.log,
                    held=held,
                    found=found,
                )
            except (PushRefusedError, PushTooLargeError) as exc:  # the same on every retry
                raise ApplicationError(str(exc), non_retryable=True) from exc
            except PushSecretError as exc:  # the step says so; the run ends `needs_human`
                refused = exc
                step.finish(StepOutcome.NEEDS_HUMAN, str(exc), outputs={"secret": str(exc)})
            else:
                step.finish(StepOutcome.PASSED, f"pushed {spec.branch} at {sha[:12]}", outputs={"head_sha": sha})
        if refused is not None:
            raise ApplicationError(str(refused), type=PUSH_SECRET_REFUSED, non_retryable=True) from refused
        return sha

    @activity.defn(name=CHECKPOINT)
    async def checkpoint(self, spec: CheckpointInput) -> CheckpointResult:
        """Push every task branch with commits the run has not pushed (module docstring); record a step if any."""
        if spec.planning:
            return await self._planning(spec)
        outside, undo_log = await undo_outside(spec, self._runner) if spec.limited and spec.before_wait else ({}, [])
        refusing = spec.limited and not spec.before_wait
        if refusing and (refused := await refuse_outside(spec, self._runner, self._reporter)) is not None:
            return refused
        retry = activity.info().attempt > 1 if activity.in_activity() else False
        committing = spec.wip and (spec.before_wait or not spec.limited)
        committed, wip_log, left_out = await self._commit_wip(spec) if committing else ([], [], {})
        wip_log = [*undo_log, *wip_log]
        changes = await record_changes(self._runner, self._reporter, spec)
        branches = [b for repo in spec.repos if (b := await self._branch(spec, repo)) is not None]
        dirty = [r.full_name for r in spec.repos if await self._dirty(spec, r, left_out.get(r.full_name, []))]
        pushed = set(spec.pushed_heads)
        unpushed = [b for b in branches if b.head not in pushed and not b.on_default]
        pushing = any(retry or b.head != b.remote for b in unpushed)
        if not pushing and not left_out:
            return CheckpointResult(dirty=dirty, changes=changes, committed=committed, outside=outside)
        async with self._reporter.step(spec.run_id, CHECKPOINT_STAGE, StepExecutor.SHELL, spec.attempt) as step:
            for line in wip_log:
                step.log(line)
            if pushing:
                result = await self._push_all(spec, unpushed, step)
            else:
                step.finish(StepOutcome.PASSED, "nothing to push")
                result = CheckpointResult(recorded=True)
            for name, files in left_out.items():
                step.warn(left_out_warning(name, files))
        wip = {b.repo.full_name: b.head for b in unpushed if result.pushed.get(b.repo.full_name) == b.head}
        wip = {name: sha for name, sha in wip.items() if spec.wip and await self._is_wip(spec, name, sha)}
        update = {"dirty": dirty, "wip": wip, "changes": changes, "committed": committed, "outside": outside}
        return result.model_copy(update=update)

    @activity.defn(name=BRANCH_HEADS)
    async def branch_heads(self, spec: BranchHeadsInput) -> dict[str, str]:
        """Return the commit each clone has checked out (full name -> SHA): a step's start, for its checkpoint."""
        return await branch_heads(self._runner, spec.handle)

    @activity.defn(name=WORKTREE_STATES)
    async def worktree_states(self, spec: BranchHeadsInput) -> dict[str, str]:
        """Return the tree of each clone's files, uncommitted and untracked included: a read-only step's start."""
        return await worktree_states(self._runner, spec.handle)

    @activity.defn(name=WORKSPACE_CHANGED)
    async def workspace_changed(self, spec: WorkspaceChangedInput) -> bool:
        """
        Whether the run has a change in any clone: a commit off its base, or an uncommitted or untracked file.

        The base is `origin/<default branch>`, the PR's (a resumed branch's own commits count). A clone git cannot
        read counts as changed, so a step is never skipped on a doubt.
        """
        for repo in spec.repos:
            worktree = spec.handle.repos.get(repo.full_name)
            if worktree is None:
                continue
            git = WorkspaceGit(self._runner, spec.handle, worktree)
            code, lines = await git("status", "--porcelain")
            if code != 0 or any(line.strip() for line in lines) or await ahead_of_default(git, repo.default_branch):
                return True
        return False

    async def _commit_wip(self, spec: CheckpointInput) -> tuple[list[str], list[str], dict[str, list[LargeFile]]]:
        """
        Commit what each clone holds uncommitted as one commit `spec.wip`, before the push.

        Return where it committed, the log, and per repository the files left out as too large for GitHub.

        `git add --all` takes tracked changes and the untracked files `.gitignore` does not exclude. A clone whose
        merge or rebase is stopped, or whose head is not on its task branch, is left as it is: committing there would
        record conflict markers or a commit no push takes. A commit that fails is logged and that clone left dirty,
        which a long wait does not take (`dirty`).
        """
        committed: list[str] = []
        lines: list[str] = []
        left_out: dict[str, list[LargeFile]] = {}
        for repo in spec.repos:
            worktree = spec.handle.repos.get(repo.full_name)
            if worktree is None or not await self._dirty(spec, repo):
                continue
            git = WorkspaceGit(self._runner, spec.handle, worktree)
            name = spec.handle.branches.get(repo.full_name, repo.branch)
            code, head = await git("symbolic-ref", "--quiet", "HEAD")
            on_branch = code == 0 and [line.strip() for line in head[:1]] == [f"refs/heads/{name}"]
            if not on_branch or await stopped_merge(git) is not None:
                lines.append(f"## {repo.full_name}: uncommitted work left as it is: a merge in progress or off {name}")
                continue
            lines.append(f"## {repo.full_name}: committing its uncommitted work")
            try:
                made, large = await commit_pending(git, lines.append, spec.wip)
                if large:
                    left_out[repo.full_name] = large
                if made:
                    committed.append(repo.full_name)
                    lines.append(f"committed {await git.value('rev-parse', 'HEAD')}")
            except (PushError, RunnerError) as exc:
                lines.append(f"warning: the uncommitted work of {repo.full_name} could not be committed: {exc}")
        return committed, lines, left_out

    async def _is_wip(self, spec: CheckpointInput, name: str, sha: str) -> bool:
        """Whether commit `sha` of repository `name` is a step's uncommitted work: its subject is `spec.wip`."""
        git = WorkspaceGit(self._runner, spec.handle, spec.handle.repos[name])
        code, lines = await git("log", "-1", "--format=%s", sha)
        return code == 0 and bool(lines) and lines[0].strip() == spec.wip

    async def _push_all(self, spec: CheckpointInput, branches: list[Branch], step: StepContext) -> CheckpointResult:
        async with self._push_token(spec.run_id, list(spec.handle.repos), step) as token:
            return await self._push_each(branches, step, token, self._run_held(spec.run_id))

    async def _push_each(
        self, branches: list[Branch], step: StepContext, token: str | None, held: dict[str, str]
    ) -> CheckpointResult:
        pushed: dict[str, str] = {}
        for branch in branches:
            url = self._runner.remote_url(branch.repo.full_name)
            try:
                ended = await push_checkpoint_branch(branch, pushed, step, url=url, token=token, held=held)
            except PushError as exc:
                if not isinstance(exc, PushRefusedError) and not last_attempt():  # a refusal never passes on a retry
                    raise
                warning = f"warning: the checkpoint of {branch.repo.full_name} failed, the run goes on: {exc}"
                step.log(warning)
                step.finish(StepOutcome.FAILED_ERROR, warning, outputs={"pushed": pushed, "warning": warning})
                return CheckpointResult(pushed=pushed, recorded=True, warning=warning)
            if ended is not None:
                return ended
        heads = ", ".join(f"{name} at {sha[:12]}" for name, sha in pushed.items())
        step.finish(StepOutcome.PASSED, f"pushed {heads}", outputs={"pushed": pushed})
        return CheckpointResult(pushed=pushed, recorded=True)
