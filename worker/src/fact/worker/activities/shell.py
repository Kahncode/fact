"""
`shell_step`: run a repository's own lint or test commands in the run's workspace, as a reported step.

The `fact_check` check is the framework's, not `.fact/repo.yaml`'s: `fact.sdk.check` on the clone's `.fact/`, with the
workspace's own SDK in fact's repository (its `.fact/project.yaml` gives it the role `factory`) and with fact `main`
through `uvx` elsewhere (`fact.core.fact_check`). `fact_dir_changed` says whether the change touches `.fact/`, so the
`Checks` step adds it only then.
"""

import time
from collections import deque

from fact.core.activity_contract import FACT_DIR_CHANGED, SHELL_STEP, FactDirChangedInput, ShellStepInput
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.fact_check import FACT_CHECK, FACTORY_ROLE, check_command
from fact.core.project_config import (
    FACT_DIR,
    PROJECT_FILE,
    REPO_FILE,
    ConfigError,
    RepoConfig,
    parse_project_repositories,
    parse_repo_config,
)
from fact.core.types import SUMMARY_MAX_BYTES, StepResult, cut_text, limit_text
from fact.worker.reporting import StepContext, StepReporter
from fact.worker.runners import ExecExit, ExecLine, Runner, RunnerError
from fact.worker.workspace_git import WorkspaceGit
from fact.worker.workspace_read import read_text
from temporalio import activity
from temporalio.exceptions import ApplicationError

TAIL_BYTES = 4096  # tail of the failing command's output kept in `outputs["failure_output"]`
TAIL_LINES = TAIL_BYTES  # every line is at least one byte, so this keeps the last TAIL_BYTES
NOT_STARTED = 127
NL = "\n"


def _tail_bytes(text: str, max_bytes: int) -> str:
    return text.encode("utf-8")[-max_bytes:].decode("utf-8", errors="ignore")


class _Tail:
    """A command's last `TAIL_LINES` lines, and the size of its whole output in bytes."""

    def __init__(self) -> None:
        self.lines: deque[str] = deque(maxlen=TAIL_LINES)
        self.total = 0

    def append(self, line: str) -> None:
        self.total += len(line.encode("utf-8")) + (1 if self.total else 0)
        self.lines.append(line)

    def text(self) -> str:
        """Return the output's end for the fix session, with a notice when it is not the whole output."""
        return cut_text(NL.join(self.lines), TAIL_BYTES, tail=True, whole="in the step's log", total=self.total)


class ShellActivities:
    def __init__(self, runner: Runner, reporter: StepReporter) -> None:
        self._runner = runner
        self._reporter = reporter

    @activity.defn(name=SHELL_STEP)
    async def shell_step(self, spec: ShellStepInput) -> StepResult:
        name = spec.check if len(spec.handle.repos) <= 1 else f"{spec.check} ({spec.repo})"
        async with self._reporter.step(spec.run_id, spec.stage_id, StepExecutor.SHELL, spec.attempt, name=name) as step:
            await self._run_check(spec, step)
        if step.result is None:
            msg = "step ended without a result"
            raise RuntimeError(msg)
        return step.result

    @activity.defn(name=FACT_DIR_CHANGED)
    async def fact_dir_changed(self, spec: FactDirChangedInput) -> bool:
        """
        Whether the clone's change touches `.fact/`: committed or not, since its merge base with the default branch.

        Without a merge base (a branch with no common history), it says yes: the check runs rather than being skipped.
        """
        worktree = spec.handle.repos.get(spec.repo)
        if worktree is None:
            msg = f"repository {spec.repo!r} is not in the workspace"
            raise ApplicationError(msg, non_retryable=True)
        git = WorkspaceGit(self._runner, spec.handle, worktree)
        code, lines = await git("merge-base", "HEAD", f"origin/{spec.default_branch}")
        if code != 0 or not lines:
            return True
        changed = await git.lines("diff", "--name-only", lines[0].strip(), "--", FACT_DIR)
        untracked = await git.lines("ls-files", "--others", "--exclude-standard", "--", FACT_DIR)
        return bool(changed or untracked)

    async def _commands(self, spec: ShellStepInput, worktree: str) -> list[list[str]]:
        """Return the check's commands: `.fact/repo.yaml`'s, or for `fact_check` the one running `fact.sdk.check`."""
        if spec.check == FACT_CHECK:
            return [check_command(factory=await self._is_factory(spec, worktree))]
        commands: list[list[str]] = getattr(await self._load_config(spec, worktree), spec.check)
        return commands

    async def _is_factory(self, spec: ShellStepInput, worktree: str) -> bool:
        """Whether the clone is fact's own repository: its `.fact/project.yaml` gives it the role `factory`."""
        relative = f"{FACT_DIR}/{PROJECT_FILE}"
        try:
            text = await read_text(self._runner, spec.handle, worktree, relative)
            # only `repositories`: a branch that changes another key of its project.yaml stays checked by its own SDK
            repos = [] if text is None else parse_project_repositories(text, f"{spec.repo}:{relative}")
        except ConfigError, RunnerError, UnicodeDecodeError:
            return False  # the check itself reports a project.yaml it cannot read
        return any(r.full_name == spec.repo and r.role == FACTORY_ROLE for r in repos)

    async def _run_check(self, spec: ShellStepInput, step: StepContext) -> None:
        worktree = self._worktree(spec)
        commands = await self._commands(spec, worktree)
        await step.record_inputs({"check": spec.check, "repo": spec.repo, "commands": commands})
        step.log(f"{spec.check} in {spec.repo}: {len(commands)} command(s)")
        deadline = time.monotonic() + spec.timeout_s
        for argv in commands:
            step.log(f"$ {' '.join(argv)}")
            tail = _Tail()
            code, timed_out = await self._exec(spec, argv, worktree, deadline, step, tail)
            if code != 0:
                reason = "timed out" if timed_out else f"exited with {code}"
                step.log(f"command {reason}")
                text = tail.text()
                outputs = {"command": argv, "exit_code": code, "failure_output": text}
                header = f"`{' '.join(argv)}` {reason}" + NL
                header = limit_text(header, SUMMARY_MAX_BYTES // 2)
                summary = header + _tail_bytes(text, SUMMARY_MAX_BYTES - len(header.encode("utf-8")))
                step.finish(StepOutcome.FAILED_CHECKS, summary, outputs)
                return
        step.finish(StepOutcome.PASSED, outputs={"commands": len(commands)})

    def _worktree(self, spec: ShellStepInput) -> str:
        """Return the clone's path in the runner's terms (a container path on `docker`), never opened on the host."""
        path = spec.handle.repos.get(spec.repo)
        if path is None:
            msg = f"repository {spec.repo!r} is not in the workspace"
            raise ApplicationError(msg, non_retryable=True)
        return path

    async def _load_config(self, spec: ShellStepInput, worktree: str) -> RepoConfig:
        """Read the clone's own `.fact/repo.yaml` (the branch's, so its changes apply) through the runner."""
        relative = f"{FACT_DIR}/{REPO_FILE}"
        source = f"{spec.repo}:{relative}"
        try:
            text = await read_text(self._runner, spec.handle, worktree, relative)
            config = None if text is None else parse_repo_config(text, source)
        except (ConfigError, RunnerError, UnicodeDecodeError) as exc:
            raise ApplicationError(str(exc), non_retryable=True) from exc
        if config is None:
            msg = f"{source}: file not found"
            raise ApplicationError(msg, non_retryable=True)
        return config

    async def _exec(  # noqa: PLR0913, PLR0917
        self,
        spec: ShellStepInput,
        argv: list[str],
        worktree: str,
        deadline: float,
        step: StepContext,
        tail: _Tail,
    ) -> tuple[int, bool]:
        remaining = max(deadline - time.monotonic(), 0.0)
        code, timed_out = -1, False
        try:
            async for item in self._runner.exec(spec.handle, argv, cwd=worktree, timeout=remaining):
                if isinstance(item, ExecLine):
                    step.log(item.text)
                    tail.append(item.text)
                elif isinstance(item, ExecExit):
                    code, timed_out = item.exit_code, item.timed_out
        except OSError as exc:  # the program does not exist or cannot start: the check failed
            step.log(str(exc))
            tail.append(str(exc))
            return NOT_STARTED, False
        return code, timed_out
