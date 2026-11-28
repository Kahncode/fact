"""The runner interface: prepare a workspace, run commands in it, tear it down."""

from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from fact.core.types import WorkspaceHandle, WorkspaceSpec


class RunnerError(RuntimeError):
    """A runner could not prepare, run or tear down a workspace."""


@dataclass(frozen=True)
class ExecLine:
    """One output line: merged stdout and stderr, or with `merge_stderr=False` one of them (`stderr` says which)."""

    text: str
    stderr: bool = False


@dataclass(frozen=True)
class ExecExit:
    """Always the last item of an `exec` stream. `exit_code` is -1 when the command timed out."""

    exit_code: int
    timed_out: bool = False


ExecOutput = ExecLine | ExecExit


@dataclass(frozen=True)
class RunnerCapabilities:
    name: str
    isolation: str  # "none" for local, "container" for docker
    runs_as_user: bool = True
    supports_resume: bool = True


class Runner(Protocol):
    task_queue: str  # the queue its handles name: the workers that reach its workspaces poll it

    async def prepare(self, spec: WorkspaceSpec) -> WorkspaceHandle:
        """Create the run's workspace: one checkout per repository on its task branch."""
        ...

    def exec(  # noqa: PLR0913 - options are keyword-only
        self,
        handle: WorkspaceHandle,
        argv: Sequence[str],
        cwd: Path | str | None = None,
        env: Mapping[str, str] | None = None,
        timeout: float | None = None,
        *,
        stdin: bytes | None = None,
        merge_stderr: bool = True,
    ) -> AsyncIterator[ExecOutput]:
        """
        Run `argv` (never a shell string) and stream its output lines, then one `ExecExit`.

        `stdin` is written to the command's standard input, then closed (without it, stdin is closed at once).
        `merge_stderr=False` keeps stderr apart: its lines come with `ExecLine.stderr` set.
        """
        ...

    async def teardown(self, handle: WorkspaceHandle) -> None:
        """Remove the workspace. Safe to call twice."""
        ...

    def capabilities(self) -> RunnerCapabilities: ...
