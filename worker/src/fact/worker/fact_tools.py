"""
fact's SDK commands (`fact-check`, `fact-scaffold`) named alone by a `Script`: the run's worker's own fact version.

A `Script` whose command starts with one of `fact.core.fact_check.FACT_TOOLS` runs that command as the runner installed
it ahead for the factory SHA the worker runs (`Runner.fact_tool`): on a `docker` runner beside `fact-harness` in its
read-only harness volume (`fact.worker.runners.sandbox_harness`), on a `local` runner from the worker's own
environment. Nothing is resolved, downloaded or built when the step runs, so AI edit's check after a turn opens no
connection and checks with the factory's version, the one its SDK snapshot names. When the runner has none, the step
fails at once, naming how it is installed (`FactToolMissingError`).
"""

from collections.abc import Sequence

from fact.core.fact_check import FACT_TOOLS
from fact.core.factory_sha import factory_sha
from fact.core.types import WorkspaceHandle
from fact.worker.runners.base import Runner


class FactToolMissingError(RuntimeError):
    """The runner has no installed copy of the fact command a `Script` names: the message says how to install it."""


def missing_message(name: str, sha: str, *, isolated: bool) -> str:
    """Return why `name` is missing and the command that installs it, by where the runner keeps fact's commands."""
    if isolated:
        return (
            f"{name} of fact {sha} is not installed in this runner's sandbox: it is installed with fact-harness in the"
            f" harness volume `fact-tools-harness-{sha}` when a run's container is made (`uv tool install` of"
            " `fact-sdk` at that commit); the worker's log says why that failed (`harness_volume_not_filled`), and a"
            " restart of the runner's workers fills it again"
        )
    return (
        f"{name} is not in this worker's environment: install fact's packages there again, with `fact runner update`"
        " on an installed runner or `uv sync` in a checkout of fact"
    )


async def resolve(runner: Runner, handle: WorkspaceHandle, argv: Sequence[str]) -> list[str]:
    """Return `argv` with a fact command first resolved to its installed path; any other command as it is."""
    command = list(argv)
    if not command or command[0] not in FACT_TOOLS:
        return command
    sha = factory_sha()
    executable = await runner.fact_tool(handle, sha, command[0])
    if executable is None:
        isolated = runner.capabilities().isolation != "none"
        raise FactToolMissingError(missing_message(command[0], sha, isolated=isolated))
    return [executable, *command[1:]]
