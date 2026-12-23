"""
The run's default workspace (`fact.sdk.run`): prepared and set up the first time a step needs it, torn down at the end.

`Run` builds on `RunWorkspace`, whose methods use the run's state and components (`handle`, `long_waits`, `base_sync`,
`github_runner`, `heads`, `interactive`, `activity`). A long wait tears the workspace down (`fact.sdk.long_waits`): the next step
that needs one prepares a fresh one.
"""

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import PREPARE_WORKSPACE, TEARDOWN_WORKSPACE
    from fact.core.enums import StepOutcome
    from fact.core.factory_project import is_factory
    from fact.core.pools import pool_owner
    from fact.core.sandboxes import STOCK_SANDBOX
    from fact.core.types import RunInput, WorkspaceHandle, WorkspaceSpec
    from fact.sdk.checkpoints import CHECKPOINT_STAGE
    from fact.sdk.checks import shell_step
    from fact.sdk.interactive_session import Interactive
    from fact.sdk.outcomes import needs_human
    from fact.sdk.stages import declarations

SETUP_STAGE = "setup"


def shares_sandbox(run: RunInput) -> bool:
    """
    Whether a chat's session folder goes in its pool's shared light sandbox, never a dry run's.

    Only on a pool of the project it works on, as sessions sharing a sandbox reach each other's files: one on the
    factory's pool, which is no project's, takes a sandbox of its own.
    """
    if run.dry:
        return False
    return not is_factory(pool_owner(run.runner_pool))


def is_chat(cls: type[object]) -> bool:
    """
    Whether the workflow is a chat: a light workspace that plans or has an `Interactive` step.

    Planning, AI edit and a gate's chat are. Its session folder goes in its pool's shared light sandbox (`shares_sandbox`), where a session prepared before its
    first message waits for it (`fact.core.prepared_sessions`).
    """
    if not getattr(cls, "light_workspace", False):
        return False
    return bool(getattr(cls, "planning", False)) or any(isinstance(s, Interactive) for s in declarations(cls))


class RunWorkspace:
    """The default workspace of a run: the part of `Run` that prepares, sets up and tears it down."""

    @property
    def chat(self) -> bool:
        """Whether the run is a chat (`is_chat`): a person is there, so nothing holds it."""
        return is_chat(type(self.workflow))

    async def workspace(self) -> WorkspaceHandle:
        """
        Return the run's default workspace, preparing it and running each repository's `setup` the first time.

        A light workspace (`FactWorkflow.light_workspace`) runs no `setup`: nothing of the repositories is executed.

        Its branches and PR never change. It lasts until the run ends or enters a long wait, which tears it down
        (`fact.sdk.long_waits`): the next call prepares a fresh one from the pushed task branches, puts back the agent
        sessions saved before the wait, and runs setup again. A setup that does not pass ends the run `needs_human`.

        Setup runs right after the workspace is prepared, before anything else touches it. Then a resumed branch the
        base moved past takes the base (`BaseSyncSteps.catch_up`), its conflicts resolved in the set up workspace, and
        setup runs once more only when that merge changed a file setup reads.
        """
        if self.handle is not None and self.set_up:
            return self.handle
        if not self.checked_out:
            self.handle = await self._prepare(checkout=True)
            self.checked_out = True
            await self.long_waits.restore()
        self.set_up = True
        if type(self.workflow).light_workspace:
            return self.handle
        await self._set_up(self.handle)
        if await self.base_sync.catch_up():
            await self._set_up(self.handle)
        return self.handle

    async def checkout(self) -> WorkspaceHandle:
        """
        Return the run's default workspace with its checkout, preparing it if needed but running no `setup`.

        For a framework session that only reads its context and the prompts (the follow-ups' `dedupe`): the workspace
        as it is when a step set it up, else a fresh checkout, which a later `workspace()` still sets up.
        """
        if not self.checked_out:
            self.handle = await self._prepare(checkout=True)
            self.checked_out = True
            await self.long_waits.restore()
        if self.handle is None:  # `_prepare` with a checkout keeps it
            msg = "the workspace was prepared without a handle"
            raise RuntimeError(msg)
        return self.handle

    async def _set_up(self, handle: WorkspaceHandle) -> None:
        """Run each repository's `setup`; one that does not pass ends the run `needs_human`."""
        for repo in handle.repos:
            step = await shell_step(self, handle, SETUP_STAGE, repo, "setup")
            if step.outcome != StepOutcome.PASSED:
                summary = f"setup ended {step.outcome}: {step.summary}"
                raise needs_human(summary)

    async def runner(self) -> WorkspaceHandle:
        """
        Return a workspace in the run's runner for a step that needs no checkout (`Script(workspace=False)`).

        The run's workspace once a step prepared it. Else it prepares it: with the checkout (but not yet set up)
        when a stage of the workflow will need one, so the workspace is prepared once; without repositories when
        none will.
        """
        if self.handle is None:
            checkout = any(s.id in {SETUP_STAGE, CHECKPOINT_STAGE} for s in type(self.workflow).stage_manifest)
            self.handle = await self._prepare(checkout=checkout)
            self.checked_out = checkout
            if checkout:
                await self.long_waits.restore()
        return self.handle

    async def _prepare(self, *, checkout: bool) -> WorkspaceHandle:
        cls = type(self.workflow)
        spec = WorkspaceSpec(
            run_id=self.input.run_id,
            task_key=self.input.task.key,
            repos=self.input.repos if checkout else [],
            # None: the worker maps it to the default of the run's own version, else the stock image; a light one
            # takes the stock image (`fact.core.sandboxes.chosen_sandbox`)
            sandbox=cls.sandbox or (STOCK_SANDBOX if cls.light_workspace else None),
            sandbox_args=list(cls.sandbox_args),
            shallow=cls.shallow_clone,
            light=cls.light_workspace,
            chat=is_chat(cls) and shares_sandbox(self.input),
            dry=self.input.dry,  # each repository cut at its `base_sha`, no remote, no token (`fact.core.dry_run`)
        )
        if self.slots.unclaimed:  # a restart's first compute: a paused pool holds it here
            await self.pool_holds.before_step()
        await self.slots.acquire()  # before the job too: it is the run's compute
        await self.github_runner.dispatch()  # a `github` pool's run: its job, the only runner of its queue
        handle = await self.activity(PREPARE_WORKSPACE, spec, WorkspaceHandle)
        self.interactive.note_container_start(handle.container_start_ms)  # a running turn's timings
        self.github_runner.note_workspace(handle)  # its job's start, from which its time limit counts
        if checkout:  # a branch taken over during a long wait ends the run before any step runs on it
            self.handle = handle  # so the run's end tears it down
            self.heads.prepared(handle)
        return handle

    def forget_workspace(self) -> None:
        """Forget the workspace a long wait tore down: the next step that needs one prepares and sets it up again."""
        self.handle = None
        self.checked_out = False
        self.set_up = False

    async def teardown(self) -> None:
        """Best effort: a workspace left behind only takes disk space."""
        if self.handle is None:
            return
        try:
            await self.activity(TEARDOWN_WORKSPACE, self.handle, type(None))
        except ActivityError as exc:
            workflow.logger.warning("teardown failed for run %s: %s", self.handle.run_id, exc.cause or exc)
