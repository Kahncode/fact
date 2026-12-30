"""
A chat's session prepared while the person types (`fact.core.prepared_sessions`), on a runner of its pool.

`prepare_chat` prepares the workspace of the run the first message would start, under its reserved id, as that run's
`prepare_workspace` would, but claims no slot and reports no step: no run exists yet. `prepare_agent` starts the
session's agent there through the harness, waiting for its first turn (`HarnessRequest.prepare`), when the harness
declares `prepare`. `discard_prepared` removes the workspace, its agent included, unless a run of this machine holds
it: the first message's run, which took it.

The run's `prepare_workspace` then finds the folder finished, as a retry would, and `adopt` puts a new chat's clones on
the task's branch: the session's agent has made no change yet.
"""

from collections.abc import Callable, Mapping

from fact.core.activity_contract import DISCARD_PREPARED, PREPARE_AGENT, PREPARE_CHAT
from fact.core.harness_spec import LIVE_SESSION, PREPARE
from fact.core.logging import get_logger
from fact.core.prepared_sessions import PREPARED_BRANCH
from fact.core.sandboxes import chosen_sandbox
from fact.core.settings import Settings
from fact.core.step_inputs import AgentStepInput
from fact.core.types import WorkspaceHandle, WorkspaceSpec
from fact.sdk.runner_configuration import MissingSecretError
from fact.worker import harness_files
from fact.worker.activities.agent import AgentActivities
from fact.worker.activities.chat_files import make_folders
from fact.worker.agent_requests import harness_request
from fact.worker.harness_logins import signed_in
from fact.worker.light_sessions import held_runs
from fact.worker.runners import Runner, RunnerError
from fact.worker.runners.workspace_files import WORKSPACE_MD, workspace_md
from fact.worker.secrets import MACHINE_LOGINS, Logins
from fact.worker.step_protocol import root_path
from fact.worker.workspace_git import WorkspaceGit
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)


async def adopt(runner: Runner, spec: WorkspaceSpec, handle: WorkspaceHandle) -> WorkspaceHandle:
    """
    Put a prepared new chat's clones on the run's task branch, and say its task in `WORKSPACE.md`; else `handle`.

    The branch starts where the prepared one is (the default branch as fetched), or at `origin/<branch>` when that
    exists. Nothing happens to a workspace whose clones are not on `PREPARED_BRANCH`.
    """
    prepared = [r for r in spec.repos if handle.branches.get(r.full_name) == PREPARED_BRANCH != r.branch]
    if not prepared:
        return handle
    branches = dict(handle.branches)
    for repo in prepared:
        git = WorkspaceGit(runner, handle, handle.repos[repo.full_name])
        pushed = await git.ok("rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{repo.branch}")
        await git.lines("checkout", "--no-track", "-B", repo.branch, f"origin/{repo.branch}" if pushed else "HEAD")
        await git.lines("branch", "-D", PREPARED_BRANCH)
        branches[repo.full_name] = repo.branch
    path = root_path(runner, handle, WORKSPACE_MD)
    await harness_files.write_bytes(runner, handle, path, workspace_md(spec, branches).encode("utf-8"))
    log.info("prepared_session_taken", run_id=spec.run_id, branches=branches)
    return handle.model_copy(update={"branches": branches})


class PreparedActivities:
    """
    A prepared chat's activities on `runner`: `default_sandbox` is the version's pool default, `agent` its agent steps'.

    `secrets` is the pool's environment the harness's secrets are filled from and `logins` its login files, as for a turn.
    """

    def __init__(  # noqa: PLR0913 - what they are built from
        self,
        runner: Runner,
        settings: Settings,
        agent: AgentActivities,
        secrets: Callable[[], Mapping[str, str]],
        default_sandbox: str | None = None,
        *,
        logins: Logins = MACHINE_LOGINS,
    ) -> None:
        self._runner, self._settings, self._agent = runner, settings, agent
        self._secrets, self._logins, self._default_sandbox = secrets, logins, default_sandbox

    @activity.defn(name=PREPARE_CHAT)
    async def prepare_chat(self, spec: WorkspaceSpec) -> WorkspaceHandle:
        """Prepare the chat's workspace under the run id its first message will take; no slot, no step."""
        if spec.sandbox is None:
            spec = spec.model_copy(update={"sandbox": chosen_sandbox(None, self._default_sandbox, light=spec.light)})
        try:
            handle = await self._runner.prepare(spec)
        except RunnerError as exc:
            raise ApplicationError(str(exc), non_retryable=True) from exc
        log.info("prepared_session_ready", run_id=spec.run_id, root=handle.root)
        return handle

    @activity.defn(name=PREPARE_AGENT)
    async def prepare_agent(self, spec: AgentStepInput) -> bool:
        """Start the session's agent for its first turn to take; whether it started (False: the harness cannot)."""
        if not (spec.harness.can(PREPARE) and spec.harness.can(LIVE_SESSION)) or spec.keep_alive_s is None:
            return False
        try:
            env, _ = await signed_in(self._runner, spec.handle, spec.harness, self._secrets(), self._logins)
        except MissingSecretError:
            return False  # the turn says so
        request = harness_request(spec, self._runner, prepare=True)
        folder = harness_files.attempt_folder(self._runner, spec.handle, spec.stage_id, spec.attempt)
        await make_folders(self._runner, spec.handle)  # the agent starts with them as folders it may open
        try:
            await harness_files.prepare(self._runner, spec.handle, folder, request.model_dump_json())
            argv = await self._agent.harness_argv(spec)
            env |= harness_files.protocol_env(self._runner, folder)
            async for _ in self._runner.exec(spec.handle, argv, env=env, merge_stderr=False):
                pass
            result = await harness_files.read_result(self._runner, spec.handle, folder)
        except RunnerError as exc:
            raise ApplicationError(str(exc), non_retryable=True) from exc
        started = not isinstance(result, str) and result.end == "answered"
        log.info("prepared_agent", run_id=spec.run_id, started=started, detail=result if not started else "")
        return started

    @activity.defn(name=DISCARD_PREPARED)
    async def discard_prepared(self, handle: WorkspaceHandle) -> bool:
        """Remove the prepared workspace and its agent unless a run of this machine holds it; whether it removed it."""
        if handle.run_id in held_runs(self._settings):  # the first message's run took it
            return False
        await self._runner.teardown(handle)
        log.info("prepared_session_discarded", run_id=handle.run_id)
        return True
