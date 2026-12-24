"""The runner interface: prepare a workspace, run commands in it, tear it down."""

from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePath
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
    """Always the last item of an `exec` stream. `exit_code` is -1 when the command timed out, stopped in its grace or not."""

    exit_code: int
    timed_out: bool = False


ExecOutput = ExecLine | ExecExit


@dataclass(frozen=True)
class RunnerCapabilities:
    name: str
    isolation: str  # "none" for local, "container" for docker
    runs_as_user: bool = True
    supports_resume: bool = True


def clone_overrides(hooks_path: str) -> tuple[tuple[str, str], ...]:
    """
    Return what fact's own git commands pass with `-c`, over the clone's `.git/config` (which the agent can edit).

    No hook (`core.hooksPath` at `hooks_path`, a location holding none), no fsmonitor command, no `ext::` remote
    running a command, and git's own programs for the `ssh` and local transports, so no setting of the clone starts a
    program of the agent's while the command holds a token.
    """
    return (
        ("core.hooksPath", hooks_path),
        ("core.fsmonitor", "false"),
        ("protocol.ext.allow", "never"),
        ("core.sshCommand", "ssh"),
        ("remote.origin.receivepack", "git-receive-pack"),
        ("remote.origin.uploadpack", "git-upload-pack"),
    )


def lfs_hooks(clone: PurePath) -> list[str]:
    """
    Return the `-c` that `git lfs install --local` runs with: `core.hooksPath` the clone's own `.git/hooks`.

    Given after `FactGit.config`, it wins over the `clone_overrides` location holding no hook (`/dev/null` on the
    `docker` pool, where git-lfs cannot make its hooks folder), so the agent's git keeps LFS's hooks as before.
    """
    return ["-c", f"core.hooksPath={clone / '.git' / 'hooks'}"]


@dataclass(frozen=True)
class FactGit:
    """
    How fact runs git itself in a runner's workspace, so that the agent working there cannot take the command over.

    `command` starts git by its absolute path, never looked up on `PATH` (where the agent can put its own `git`); on
    the `docker` pool through `/usr/bin/env`, which turns the agent user's and the system git config off and limits
    `PATH` to root-owned folders for the programs git starts itself (`git-lfs`, the transports). `config` is passed
    with `-c`, so it wins over the clone's `.git/config` (`clone_overrides`, plus the runner's credential helper).
    """

    command: tuple[str, ...]
    config: tuple[tuple[str, str], ...] = ()

    def argv(self, args: Sequence[str]) -> list[str]:
        """Return the command running `git <args>`."""
        flags = [flag for key, value in self.config for flag in ("-c", f"{key}={value}")]
        return [*self.command, *flags, *args]


@dataclass(frozen=True)
class FactBetterleaks:
    """
    How fact runs the pinned betterleaks over a clone's commits before it pushes them (`fact.worker.push_check`).

    `command` starts it by its absolute path: on `local` the host's (`fact.core.secrets.binary`), on `docker` the linux
    one in the read-only tools volume (`sandbox_tools`), through `/usr/bin/env` as `FactGit` does, so the git it starts
    is the image's `/usr/bin/git` with no user or system config (on `local`, `env` puts fact's git first on `PATH`).
    `null` is an empty file: its ignore file.
    """

    command: tuple[str, ...]
    null: str
    env: Mapping[str, str] = field(default_factory=dict)  # on `local`: `PATH` starting with fact's git's folder


class Runner(Protocol):
    task_queue: str  # the queue its handles name: the workers that reach its workspaces poll it
    fact_git: FactGit  # how fact runs its own git commands in its workspaces (`fact.worker.workspace_git`)
    # the shell fact's own `sh -c` commands in its workspaces start by (reading and writing files in a container): an
    # absolute path on `docker`, never looked up on the `PATH` the agent can write
    fact_sh: str
    fact_betterleaks: Callable[[], FactBetterleaks]  # how it runs betterleaks there (the push check)
    # the URL each repository (`owner/repo`) is cloned from, its clones' `origin`: the only one a push with the write
    # token goes to (`fact.worker.git_push`)
    remote_url: Callable[[str], str]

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
        grace: float = 0.0,
    ) -> AsyncIterator[ExecOutput]:
        """
        Run `argv` (never a shell string) and stream its output lines, then one `ExecExit`.

        At `timeout` the command is killed; with `grace`, its processes are asked to stop first (SIGTERM, Ctrl-Break on
        Windows) and killed if they still run `grace` seconds later. What it had written comes out either way.

        `stdin` is written to the command's standard input, then closed (without it, stdin is closed at once).
        `merge_stderr=False` keeps stderr apart: its lines come with `ExecLine.stderr` set.
        """
        ...

    async def teardown(self, handle: WorkspaceHandle) -> None:
        """Remove the workspace. Safe to call twice."""
        ...

    async def fact_harness(self, handle: WorkspaceHandle, sha: str) -> str | None:
        """
        Return the path of `fact-harness` installed at factory SHA `sha` for the workspace; None: run it with `uvx`.

        A `docker` runner's read-only harness volume (`sandbox_harness`); a `local` runner has none.
        """
        ...

    async def fact_tool(self, handle: WorkspaceHandle, sha: str, name: str) -> str | None:
        """
        Return the path of fact's SDK command `name` (`fact-check`) at factory SHA `sha` for the workspace, or None.

        Installed ahead, never fetched (`fact.worker.fact_tools`): a `docker` runner's harness volume, a `local`
        runner's own environment. None when it is not there.
        """
        ...

    async def login_file(self, handle: WorkspaceHandle, login: Path) -> str:
        """
        Return where the workspace's commands find `login`, a harness's login file of this machine, readable there.

        The file itself on `local`, its mounted folder on `docker` (`docker_logins`): never a copy, as the agent's CLI
        refreshes it in place. A path that is not there tells the harness it has no login.
        """
        ...

    def capabilities(self) -> RunnerCapabilities: ...
