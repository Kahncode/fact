"""
What a run asks the machine holding its workspace, to choose a session's harness (`fact.sdk.run_machine`).

`has_secret` looks where a harness's secrets are filled from (`fact.worker.secrets`) and answers yes or no: the value
goes nowhere. `can_use_harness` looks for the harness's CLI where its session would run, on `PATH` on `local` and in the
run's container on `docker`, and for what it signs in with.
"""

import shutil
from collections.abc import Callable, Mapping
from pathlib import Path

from fact.core.activity_contract import CAN_USE_HARNESS, HAS_SECRET
from fact.core.step_inputs import CanUseHarnessInput, HasSecretInput
from fact.core.types import WorkspaceHandle
from fact.worker.runners import Runner, RunnerError
from fact.worker.runners.base import ExecExit
from fact.worker.secrets import MACHINE_LOGINS, Logins, missing_secrets
from fact.worker.step_protocol import local
from temporalio import activity
from temporalio.exceptions import ApplicationError

LOOKUP_TIMEOUT_S = 60.0
NOT_FOUND = (1, 127)  # `command -v` of a program that is not there, by shell


async def has_program(runner: Runner, handle: WorkspaceHandle, program: str) -> bool:
    """Whether `program` starts in the workspace: a name on `PATH`, or a path from the workspace's root."""
    if local(runner):
        named = Path(program).name == program
        return shutil.which(program if named else str(Path(handle.root) / program)) is not None
    argv = [runner.fact_sh, "-c", 'command -v "$0" >/dev/null 2>&1', program]
    code = -1
    async for item in runner.exec(handle, argv, timeout=LOOKUP_TIMEOUT_S):
        if isinstance(item, ExecExit):
            code = item.exit_code
    if code not in {0, *NOT_FOUND}:
        msg = f"looking for {program} in the sandbox failed (exit {code})"
        raise RunnerError(msg)
    return code == 0


class MachineActivities:
    """`runner` holds the run's workspace; `secrets` and `logins` read what its pool supplies, as for a session."""

    def __init__(
        self, runner: Runner, secrets: Callable[[], Mapping[str, str]], logins: Logins = MACHINE_LOGINS
    ) -> None:
        self._runner, self._secrets, self._logins = runner, secrets, logins

    @activity.defn(name=HAS_SECRET)
    async def has_secret(self, spec: HasSecretInput) -> bool:
        return bool(self._secrets().get(spec.name))

    @activity.defn(name=CAN_USE_HARNESS)
    async def can_use_harness(self, spec: CanUseHarnessInput) -> bool:
        if missing_secrets(spec.harness, self._secrets(), self._logins):
            return False
        try:
            return await has_program(self._runner, spec.handle, spec.harness.cli)
        except RunnerError as exc:
            raise ApplicationError(str(exc)) from exc  # the runner's trouble: retried
