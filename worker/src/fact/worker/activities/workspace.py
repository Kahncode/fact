"""
Workspace activities.

`prepare_workspace`: create the run's workspace on a runner, reported as a `shell` step in stage `prepare`. Its handle
names each task branch's remote head (`remote_heads`), which the run checks against its own commits (`fact.sdk.heads`). Like every
activity it heartbeats (the worker's wrapper), so a retry starts only once Temporal has given up on (and canceled) a
stale attempt. On a runner with slots (`fact.worker.slots`) it first claims the run's slot, failing retryably
(`SLOTS_FULL`) when none is free, unless it is a light workspace, which a person waits on: it comes on the pool's
past-cap queue and holds a slot past the runner's size. Its handle names the runner machine's queue, so the run's
later steps go there. A chat prepared while its person typed is under the run's id already, finished: it is taken as
it is, a new chat's clones put on the task's branch (`fact.worker.activities.prepared.adopt`).

`sync_base`: fetch, then merge each repository's default branch into the run's branch, all through `Runner.exec`,
reported as a `shell` step; it names what the merge changed of what `setup` reads, so the run sets up again only then.

`teardown_workspace`: remove it once the run's work is pushed, and free its slot; bookkeeping, not reported as a step.
"""

from fact.core.activity_contract import PREPARE_WORKSPACE, SYNC_BASE, TEARDOWN_WORKSPACE
from fact.core.activity_specs import INFRA_RETRY
from fact.core.config_files import ConfigError
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.git_inputs import SyncBaseInput
from fact.core.project_config import FACT_DIR, REPO_FILE, Command, parse_repo_config
from fact.core.sandboxes import chosen_sandbox
from fact.core.types import BranchHead, StepResult, WorkspaceHandle, WorkspaceSpec
from fact.worker.activities.prepared import adopt
from fact.worker.base_merge import merge_base
from fact.worker.reporting import StepContext, StepReporter
from fact.worker.runners import Runner
from fact.worker.runners.base import RunnerError
from fact.worker.setup_inputs import setup_inputs
from fact.worker.slots import SLOTS_FULL, Slots, SlotsFullError
from fact.worker.workspace_git import WorkspaceGit
from fact.worker.workspace_read import read_text
from temporalio import activity
from temporalio.exceptions import ApplicationError

PREPARE_STAGE = "prepare"
LAST_CLAIMS = INFRA_RETRY.maximum_attempts - 1  # the attempt from which a claim no longer waits for a free slot


class WorkspaceActivities:
    def __init__(
        self,
        runner: Runner,
        reporter: StepReporter,
        default_sandbox: str | None = None,
        slots: Slots | None = None,
    ) -> None:
        self._runner = runner
        self._reporter = reporter
        self._default_sandbox = default_sandbox  # the pool default of the version these activities serve
        self._slots = slots  # the runner's slots on the pool, shared by every version it serves; None: no cap

    def _claim(self, run_id: str, *, past_cap: bool) -> bool:
        """Claim the run's slot (past the size for a light workspace); return whether this attempt claimed it."""
        if self._slots is None:
            return False
        workflow_id = activity.info().workflow_id if activity.in_activity() else run_id
        try:
            return self._slots.claim(run_id, workflow_id or run_id, past_cap=past_cap)
        except SlotsFullError as exc:
            raise ApplicationError(str(exc), type=SLOTS_FULL) from exc

    @activity.defn(name=PREPARE_WORKSPACE)
    async def prepare_workspace(self, spec: WorkspaceSpec) -> WorkspaceHandle:
        attempt = activity.info().attempt if activity.in_activity() else 1
        if spec.sandbox is None:  # the workflow names none: its own version's default (never another's), else stock
            spec = spec.model_copy(update={"sandbox": chosen_sandbox(None, self._default_sandbox, light=spec.light)})
        # on its last attempts past the size, as a light one: refusals alone never fail a run
        claimed = self._claim(spec.run_id, past_cap=spec.light or attempt >= LAST_CLAIMS)
        try:
            return await self._prepare(spec, attempt)
        except BaseException:
            if claimed and self._slots is not None:
                self._slots.release(spec.run_id)
            raise

    async def _prepare(self, spec: WorkspaceSpec, attempt: int) -> WorkspaceHandle:
        inputs = {"task_key": spec.task_key, "repos": [r.full_name for r in spec.repos]}
        async with self._reporter.step(spec.run_id, PREPARE_STAGE, StepExecutor.SHELL, attempt, inputs=inputs) as step:
            step.log(f"preparing workspace for {spec.task_key}: {', '.join(r.full_name for r in spec.repos)}")
            handle = await self._runner.prepare(spec)  # a stale attempt is canceled at its next heartbeat
            handle = await adopt(self._runner, spec, handle)  # a chat prepared while its person typed
            for repo in spec.repos:
                step.log(f"{repo.full_name} -> {handle.repos[repo.full_name]} on {handle.branches[repo.full_name]}")
            handle = await self._behind_base(spec, handle, step)
            handle = await self._remote_heads(spec, handle)
            outputs = {"root": handle.root, "branches": handle.branches, "behind_base": handle.behind_base}
            step.finish(StepOutcome.PASSED, outputs=outputs)
        return handle

    async def _behind_base(self, spec: WorkspaceSpec, handle: WorkspaceHandle, step: StepContext) -> WorkspaceHandle:
        """
        Name the repositories whose branch lacks `origin/<default_branch>`, for the run to merge it once set up.

        Only a resumed branch can be: a new one starts at the default branch. A failed check counts as behind, so the
        merge step runs and reports what is wrong. A dry run's never is: it works from the commit it names and has no
        remote to merge from, though a scoring run's clone holds the default branch's newer head.
        """
        if spec.dry:
            return handle
        behind: list[str] = []
        for repo in spec.repos:
            git = WorkspaceGit(self._runner, handle, handle.repos[repo.full_name])
            if not await git.ok("merge-base", "--is-ancestor", f"origin/{repo.default_branch}", "HEAD"):
                step.log(f"{repo.full_name}: {handle.branches[repo.full_name]} is behind origin/{repo.default_branch}")
                behind.append(repo.full_name)
        return handle.model_copy(update={"behind_base": behind})

    async def _remote_heads(self, spec: WorkspaceSpec, handle: WorkspaceHandle) -> WorkspaceHandle:
        """
        Name each remote task branch's head (`origin/<branch>`) and its git author, for the run's own-commits check.

        A branch not pushed yet has none (`fact.sdk.heads`).
        """
        heads: dict[str, BranchHead] = {}
        for repo in spec.repos:
            git = WorkspaceGit(self._runner, handle, handle.repos[repo.full_name])
            code, lines = await git("log", "-1", "--format=%H%x09%an", f"refs/remotes/origin/{repo.branch}", "--")
            if code == 0 and lines and "\t" in lines[0]:
                sha, author = lines[0].strip().split("\t", 1)
                heads[repo.full_name] = BranchHead(repo=repo.full_name, branch=repo.branch, sha=sha, author=author)
        return handle.model_copy(update={"remote_heads": heads})

    @activity.defn(name=SYNC_BASE)
    async def sync_base(self, spec: SyncBaseInput) -> StepResult:
        """
        Fetch, then merge `origin/<default_branch>` into each worktree: `passed`, or `failed_checks` on a conflict.

        `outputs.merged` lists the repositories that got a merge commit, `outputs.conflicts` the unmerged paths per
        repository, `outputs.setup_inputs` the paths a merge (this step's, or one a resolve session concluded) changed
        that the repository's `setup` reads (`fact.worker.setup_inputs`); a conflicting merge stays in progress for an agent to resolve. A failed fetch is retried; the merge
        failing another way (a dirty worktree, a missing branch) is not: it needs a person. It heartbeats (the worker's
        wrapper), so an attempt
        is only abandoned when its worker is gone or stuck, and Temporal then cancels it at its next heartbeat; no
        in-process lock, which a retry on another worker or after a restart would not see.
        """
        async with self._reporter.step(spec.run_id, spec.stage_id, StepExecutor.SHELL, spec.attempt) as step:
            await self._sync(spec, step)
        if step.result is None:
            msg = "step ended without a result"
            raise RuntimeError(msg)
        return step.result

    async def _sync(self, spec: SyncBaseInput, step: StepContext) -> None:
        merged: list[str] = []
        conflicts: dict[str, list[str]] = {}
        inputs: dict[str, list[str]] = {}
        for repo in spec.repos:
            worktree = spec.handle.repos.get(repo.full_name)
            if not worktree:
                continue
            await self._fetch(spec.handle, worktree)
            try:
                result = await merge_base(
                    self._runner, spec.handle, worktree, repo.default_branch, step.log, verify_only=spec.verify_only
                )
            except RunnerError as exc:
                raise ApplicationError(str(exc), non_retryable=True) from exc
            step.log(f"{repo.full_name}: {result.state} with origin/{repo.default_branch}")
            if result.state == "merged":
                merged.append(repo.full_name)
            elif result.state == "conflicted":
                conflicts[repo.full_name] = list(result.conflicts)
            if result.changed and (found := setup_inputs(result.changed, await self._setup(spec, worktree))):
                step.log(f"{repo.full_name}: the merge changed what setup reads: {', '.join(found)}")
                inputs[repo.full_name] = found
        outputs = {"merged": merged, "conflicts": conflicts, "setup_inputs": inputs}
        if conflicts:
            files = sum(len(paths) for paths in conflicts.values())
            step.finish(StepOutcome.FAILED_CHECKS, f"{files} files conflict with the base branch", outputs)
        else:
            step.finish(StepOutcome.PASSED, "merged the base branch" if merged else "up to date", outputs)

    async def _setup(self, spec: SyncBaseInput, worktree: str) -> list[Command]:
        """Return the merged clone's `setup` commands; none when its `.fact/repo.yaml` cannot be read (setup says why)."""
        relative = f"{FACT_DIR}/{REPO_FILE}"
        try:
            text = await read_text(self._runner, spec.handle, worktree, relative)
            config = None if text is None else parse_repo_config(text, relative)
        except ConfigError, RunnerError, UnicodeDecodeError:
            return []
        return [] if config is None else config.setup

    async def _fetch(self, handle: WorkspaceHandle, worktree: str) -> None:
        """`git fetch` with the read token the runner gives every command; a `RunnerError` is retried (the network)."""
        code, lines = await WorkspaceGit(self._runner, handle, worktree)("fetch", "--prune", "origin")
        if code != 0:
            msg = f"git fetch failed ({code}) in {worktree}: {' '.join(lines)[-1000:]}"
            raise RunnerError(msg)

    @activity.defn(name=TEARDOWN_WORKSPACE)
    async def teardown_workspace(self, handle: WorkspaceHandle) -> None:
        await self._runner.teardown(handle)
        if self._slots is not None:
            self._slots.release(handle.run_id)
