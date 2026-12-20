"""
Git in a run's clone, always through `Runner.exec`: on the host with `LocalRunner`, in the container with `DockerRunner`.

Every workspace step that runs git (`sync_base`, `push_branch`, `checkpoint`, `land_plan`) goes through
here, so no activity opens a path of `WorkspaceHandle.repos` itself. The runner adds what its pool gives every command
(the `docker` pool: a fresh read token); a caller's `env` wins.

The agent controls the sandbox, so every command here runs git as the runner's `fact_git` says
(`fact.worker.runners.base.FactGit`): by its absolute path, never `PATH`, with the clone's hooks and the settings of
`clone_overrides` turned off and, on the `docker` pool, the agent user's git config ignored
(`docs/spec/runners.md`, Execution zones).
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from fact.core.types import WorkspaceHandle
from fact.worker.runners.base import ExecExit, ExecLine, Runner, RunnerError

GIT_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_EDITOR": "true", "GIT_MERGE_AUTOEDIT": "no"}
GIT_TIMEOUT_S = 600.0


@dataclass(frozen=True)
class WorkspaceGit:
    """`git` in one clone of a run's workspace; `worktree` is its path in `handle.repos`."""

    runner: Runner
    handle: WorkspaceHandle
    worktree: str

    async def __call__(
        self,
        *args: str,
        env: Mapping[str, str] | None = None,
        redact: Callable[[str], str] = str,
        stdin: str | None = None,
    ) -> tuple[int, list[str]]:
        """
        Run `git <args>`; return its exit code and its merged output lines, each passed through `redact`.

        `stdin` is written to its standard input (`git cat-file --batch`), else that is closed.
        """
        lines: list[str] = []
        code = -1
        stream = self.runner.exec(
            self.handle,
            self.runner.fact_git.argv(args),
            cwd=self.worktree,
            env={**GIT_ENV, **(env or {})},
            timeout=GIT_TIMEOUT_S,
            stdin=None if stdin is None else stdin.encode("utf-8"),
        )
        async for item in stream:
            if isinstance(item, ExecLine):
                lines.append(redact(item.text))
            elif isinstance(item, ExecExit):
                code = item.exit_code
        return code, lines

    async def ok(self, *args: str) -> bool:
        code, _ = await self(*args)
        return code == 0

    async def lines(self, *args: str) -> list[str]:
        """Return the non-empty output lines of `git <args>`, stripped; `RunnerError` unless it exits 0."""
        code, lines = await self(*args)
        if code != 0:
            msg = f"git {' '.join(args)} failed ({code}) in {self.worktree}: {' '.join(lines)[-500:]}"
            raise RunnerError(msg)
        return [line.strip() for line in lines if line.strip()]

    async def value(self, *args: str) -> str:
        """Return the first output line of `git <args>`, stripped; `RunnerError` unless it exits 0."""
        code, lines = await self(*args)
        if code != 0:
            msg = f"git {' '.join(args)} failed ({code}) in {self.worktree}: {' '.join(lines)[-500:]}"
            raise RunnerError(msg)
        return lines[0].strip() if lines else ""


async def branch_heads(runner: Runner, handle: WorkspaceHandle) -> dict[str, str]:
    """Return the commit each clone of the workspace has checked out (full name -> SHA); a clone without one is left out."""
    heads: dict[str, str] = {}
    for full_name, worktree in handle.repos.items():
        code, lines = await WorkspaceGit(runner, handle, worktree)("rev-parse", "--verify", "--quiet", "HEAD^{commit}")
        if code == 0 and lines:
            heads[full_name] = lines[0].strip()
    return heads


def moved_warning(before: dict[str, str], after: dict[str, str]) -> str | None:
    """Say which branch heads moved between `before` and `after`, for a step declared `writes=False`; None if none."""
    moved = sorted(name for name, sha in after.items() if before.get(name) != sha)
    if not moved:
        return None
    names = ", ".join(f"{name} ({before.get(name, 'none')[:12]} -> {after[name][:12]})" for name in moved)
    return f"warning: this step is declared writes=False but moved the branch head of {names}; no checkpoint pushed it"
