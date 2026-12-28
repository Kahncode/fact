"""
Fact's own commands in a run's container (`DockerRunner`): run, written files, the read token each gets.

A command of fact's own (a clone's git, the container's set-up, a file written whole) runs through `docker exec` as
`Runner.exec` does, with a timeout and the container started when it is stopped; its failure is a warning and a
`RunnerError` carrying the output. The one exception is a command asking a question, whose other exit codes are
`answers` (`fact.worker.runners.repo_cache.Git`) when it printed nothing: the same code with output is a failure.
"""

from collections.abc import Mapping, Sequence
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from fact.core.logging import get_logger
from fact.worker.runners.base import ExecLine, RunnerError
from fact.worker.runners.docker_cli import SH, WORKSPACE
from fact.worker.runners.docker_exec import ExecOptions
from fact.worker.runners.sandbox_git import AGENT_HELPER, CHECK_GIT, FACT_GIT, TOKEN_ENV

if TYPE_CHECKING:
    from fact.worker.runners.docker import DockerRunner

log = get_logger(__name__)

GIT_TIMEOUT = 600.0
_GIT_ENV = {"GIT_TERMINAL_PROMPT": "0"}
_WRITE_FILE = 'printf %s "$FACT_FILE_TEXT" > "$0" && mv "$0" "$1"'


class DockerCommands:
    """The commands of fact's own `DockerRunner` runs in its container; the runner subclasses it and gives it `_exec` and `_github`."""

    async def _set_up(self: DockerRunner, container: str) -> None:
        """Fact's own set-up of a new container: its git checked, and the agent's credential helper."""
        await self._run(container, CHECK_GIT, WORKSPACE, {})  # fact's own git runs from there
        await self._run(container, AGENT_HELPER, WORKSPACE, _GIT_ENV)  # the agent's git: fact's ignores it

    async def _write(self: DockerRunner, container: str, path: PurePosixPath, text: str) -> None:
        """Write a file in the container and rename it into place, so a half-written one never counts."""
        partial = path.with_name(f".{path.name}.partial")
        argv = [SH, "-c", _WRITE_FILE, str(partial), str(path)]
        await self._run(container, argv, WORKSPACE, {"FACT_FILE_TEXT": text})

    async def _token_env(self: DockerRunner, run_id: str, full_names: Sequence[str]) -> dict[str, str]:
        if self._github is None or not full_names:
            return {}
        return {TOKEN_ENV: await self._github.token(run_id, full_names, "read")}

    async def _run(  # noqa: PLR0913 - the command, where it runs, then how its failure reads
        self: DockerRunner,
        container: str,
        argv: Sequence[str],
        cwd: PurePosixPath,
        env: Mapping[str, str],
        *,
        answers: Sequence[int] = (),
        name: Sequence[str] | None = None,
    ) -> str:
        """
        Run a command of fact's own in `container`; its output, or `RunnerError` with it unless it exits 0.

        `answers` are the other exit codes that answer a question (`repo_cache.Git`) when it printed nothing: neither a
        warning nor an error. A failure is reported by the words of `name`, else the first two of `argv`.
        """
        lines: list[str] = []
        code = -1
        async for item in self._exec(container, argv, cwd, env, ExecOptions(GIT_TIMEOUT)):
            if isinstance(item, ExecLine):
                lines.append(item.text)
            else:
                code = item.exit_code
        out = "\n".join(lines)
        if code != 0 and (code not in answers or out.strip()):
            words = list(argv[:2] if name is None else name)
            log.warning("container_command_failed", container=container, argv=words, exit_code=code, output=out)
            msg = f"{' '.join(words)} failed ({code}) in {container}: {out}"
            raise RunnerError(msg)
        return out

    async def _git(
        self: DockerRunner,
        container: str,
        args: Sequence[str],
        cwd: PurePosixPath,
        env: Mapping[str, str] | None = None,
        *,
        answers: Sequence[int] = (),
    ) -> str:
        argv = FACT_GIT.argv(args)
        env = {**_GIT_ENV, **(env or {})}
        return (await self._run(container, argv, cwd, env, answers=answers, name=["git", *args])).strip()
