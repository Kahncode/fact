"""
`agent_step`: run one agent session by the harness protocol in the run's sandbox, as a reported step.

The runner knows the protocol (`fact.core.harness_protocol`), never a harness: the step's harness value
(`AgentStepInput.harness`, `fact.core.harness_spec`) gives the command, its environment, arguments, model, tools. It
writes the request, starts the command through `Runner.exec` (`fact-harness <name>` from the run's factory version,
`fact.core.fact_harness`; any other command as it is) with the protocol's variables, the value's environment and each
secret it references filled from the pool's environment, or the login file it signs in with named
(`fact.worker.harness_logins`: to that command alone, and scrubbed
from the step's log, transcripts and result), heartbeats with the progress its events give, kills it on cancel, stops it at the
step's time limit (asked first, so it writes its result: `fact.worker.step_limits`), stores both transcripts, records the session files
its result names (for `save_session`), gives a session that takes a person's instructions its
`FACT_HARNESS_STEERING` file (`fact.worker.activities.steering`), validates its structured answer and maps how the session ended to the step's
outcome (`fact.worker.activities.agent_outcome`); a session that answered also returns the agent's final text
(`StepResult.final_message`), an interactive turn's reply, and its part of the turn's timings
(`outputs.timings`, `fact.worker.turn_timing`), which the workflow records on the step once the turn ended.
"""

import asyncio
import json
import time
from collections.abc import Callable, Coroutine, Mapping
from pathlib import Path
from typing import Any

from fact.core.activity_contract import AGENT_INTERRUPTED, AGENT_STEP
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.fact_check import FACT_REF
from fact.core.fact_harness import FACT_HARNESSES, harness_command
from fact.core.factory_sha import UNKNOWN, factory_sha
from fact.core.harness_protocol import (
    MISSING_SECRETS_OUTPUT,
    SESSION_END_OUTPUT,
    STEERING_ENV,
    HarnessRequest,
    HarnessResult,
)
from fact.core.harness_spec import FACT_HARNESS
from fact.core.step_inputs import AgentStepInput
from fact.core.step_limits import LIMIT_OUTPUT
from fact.core.turn_timings import TIMINGS_KEY
from fact.core.types import StepResult
from fact.sdk.runner_configuration import MissingSecretError
from fact.worker import harness_files
from fact.worker.activities.agent_outcome import Judged, denied, final_text, judge, limited, reached_limit
from fact.worker.activities.agent_prompt import Prompts, home
from fact.worker.agent_requests import harness_request, session_folder
from fact.worker.factory_clone import has_unmerged_paths, is_factory_clone
from fact.worker.harness_logins import signed_in
from fact.worker.harness_session import FOLLOW_INTERVAL_S, INTERACTIVE_FOLLOW_INTERVAL_S, HarnessRun, Progress
from fact.worker.reporting import StepContext, StepReporter
from fact.worker.runners import Runner, RunnerError
from fact.worker.secrets import MACHINE_LOGINS, Logins, runner_secrets
from fact.worker.step_inputs import record_agent
from fact.worker.step_limits import WorkspaceState, after_limit, time_left, workspace_state
from fact.worker.turn_timing import step_timing
from fact.worker.usage_watch import OnUsage, Refusal
from fact.worker.workspace_git import branch_heads, moved_warning
from temporalio import activity
from temporalio.exceptions import ApplicationError

__all__ = ["AgentActivities", "AgentStepInput"]

type HarnessCommand = Callable[[AgentStepInput], Coroutine[Any, Any, list[str]]]
type Secrets = Callable[[], Mapping[str, str]]


class AgentActivities:
    """
    `runner` holds the run's workspace: the prompts are read from its clone; the harness runs in its root.

    `secrets` reads the environment the runner's pool supplies (default: the runner's `.env` and environment), from
    which each secret a harness references is filled, for that command alone; `logins` says which login files the runner
    home holds. `on_usage` is the runner's usage watch.
    `command` replaces the harness command (tests).
    """

    def __init__(  # noqa: PLR0913 - keyword-only options
        self,
        reporter: StepReporter,
        runner: Runner,
        on_usage: OnUsage | None = None,
        *,
        secrets: Secrets = runner_secrets,
        logins: Logins = MACHINE_LOGINS,
        command: HarnessCommand | None = None,
        follow_interval: float | None = None,
        base_root: Path | None = None,
    ) -> None:
        self._reporter = reporter
        self._runner = runner
        self._on_usage = on_usage
        self._secrets, self._logins = secrets, logins
        self._command = command or self._fact_harness
        self._follow_interval = follow_interval
        self._prompts = Prompts(runner, reporter, base_root)

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        reporter = self._reporter.step(
            spec.run_id,
            spec.stage_id,
            StepExecutor.AGENT,
            spec.attempt,
            harness=spec.harness.name,
            model=spec.harness.model,
            name=spec.prompt_name,
        )
        progress = Progress(spec.stage_id, step_timing(spec.message_at))
        progress.report()
        try:
            async with reporter as step:
                before = None if spec.writes else await branch_heads(self._runner, spec.handle)
                await self._run(spec, step, progress)
                if before is not None and (
                    moved := moved_warning(before, await branch_heads(self._runner, spec.handle))
                ):
                    step.warn(moved)
        except asyncio.CancelledError:
            details = activity.cancellation_details() if activity.in_activity() else None
            if details is None or not details.worker_shutdown:
                raise
            msg = f"the worker stopped during the {spec.stage_id} session"
            raise ApplicationError(msg, progress.session_id, type=AGENT_INTERRUPTED, non_retryable=True) from None
        if step.result is None:
            msg = "step ended without a result"
            raise RuntimeError(msg)
        outputs = step.result.outputs if step.step_id is None else {**step.result.outputs, "step_id": step.step_id}
        if progress.timings is not None:  # an interactive turn's: the workflow completes and records them
            timings = progress.timing.finished(progress.timings)  # the step ended now, its outcome recorded
            outputs = {**outputs, TIMINGS_KEY: timings.model_dump(mode="json", exclude_none=True)}
        return step.result.model_copy(update={"session_id": progress.session_id, "outputs": outputs})

    async def harness_argv(self, spec: AgentStepInput) -> list[str]:
        """Return the command the session's harness runs with (`_fact_harness`, or the tests' own)."""
        return await self._command(spec)

    async def _fact_harness(self, spec: AgentStepInput) -> list[str]:
        """
        Return the harness's argv; any command runs as it is but `fact-harness <name>`, which is fact's own.

        It is the home clone's in fact's repository, unless that clone holds unmerged paths (its files carry conflict
        markers, so the clone's own harness may not start, and the `resolve_conflicts` session that would fix them
        never could); otherwise, and then, the factory SHA's the worker runs: the runner's installed one when it has
        one (a `docker` runner's harness volume), else through `uvx`.
        """
        command = list(spec.harness.command)
        if command[0] != FACT_HARNESS:
            return command
        name = command[1] if len(command) > 1 else ""
        if name not in FACT_HARNESSES:
            msg = f"{FACT_HARNESS} has no harness {name!r}; it ships: {', '.join(sorted(FACT_HARNESSES))}"
            raise ApplicationError(msg, non_retryable=True)
        if not spec.factory_prompts:
            repo, clone = home(spec)
            if await is_factory_clone(self._runner, spec.handle, repo, clone) and not await has_unmerged_paths(
                self._runner, spec.handle, clone
            ):
                return harness_command(name, factory_clone=clone) + command[2:]
        sha = factory_sha()
        if sha == UNKNOWN:
            return harness_command(name, ref=FACT_REF) + command[2:]
        executable = await self._runner.fact_harness(spec.handle, sha)  # installed ahead (`docker`), else uvx
        return harness_command(name, executable=executable, ref=sha) + command[2:]

    async def _start(
        self, spec: AgentStepInput, step: StepContext, progress: Progress
    ) -> tuple[HarnessRequest, str, list[str], WorkspaceState | None]:
        """
        Render the prompt; return the request, the attempt's folder, the harness command and what the clones hold.

        Then the step's inputs are recorded, the request written and the command resolved side by side, while
        git reads the clones: a person may wait on the turn. The first failure is the step's, as it would be alone.
        """
        prompt, schema, values, instructions = await self._prompts.prompt(spec, await self._prompts.handoff(spec, step))
        progress.timing.mark_rendered()
        request = harness_request(spec, self._runner, prompt=prompt, schema=schema, instructions=instructions)
        folder = harness_files.attempt_folder(self._runner, spec.handle, spec.stage_id, spec.attempt)
        try:
            async with asyncio.TaskGroup() as group:
                group.create_task(record_agent(step, spec, values, prompt, instructions))  # the step's Inputs
                group.create_task(self._prepare(spec, folder, request))
                command = group.create_task(self._command(spec))
                state = group.create_task(workspace_state(self._runner, spec.handle))
        except ExceptionGroup as failed:
            raise failed.exceptions[0] from None
        progress.timing.mark_written()
        return request, folder, command.result(), state.result()

    async def _prepare(self, spec: AgentStepInput, folder: str, request: HarnessRequest) -> None:
        try:
            await harness_files.prepare(self._runner, spec.handle, folder, request.model_dump_json())
        except RunnerError as exc:
            raise ApplicationError(str(exc)) from exc  # the runner's trouble: retried

    async def _run(self, spec: AgentStepInput, step: StepContext, progress: Progress) -> None:
        started = time.monotonic()
        try:
            harness_env, held = await signed_in(self._runner, spec.handle, spec.harness, self._secrets(), self._logins)
        except MissingSecretError as exc:  # a runner configuration error: the workflow pauses the pool and waits
            step.log(str(exc))
            outputs = {SESSION_END_OUTPUT: "credential_error", MISSING_SECRETS_OUTPUT: exc.names}
            step.finish(StepOutcome.FAILED_ERROR, str(exc), outputs)
            return
        step.held = held
        request, folder, argv, before = await self._start(spec, step, progress)
        env = harness_env | harness_files.protocol_env(self._runner, folder)
        if spec.steering:  # a person's instructions, appended by `deliver_steering` while it runs
            env[STEERING_ENV] = harness_files.steering_path(self._runner, spec.handle, spec.stage_id, spec.attempt)
        harness = spec.harness
        step.log(
            f"{spec.stage_id}: {harness.name} / {harness.model}, prompt {spec.prompt_name!r}, cwd {spec.handle.root}"
            + (f", agent in {request.working_directory}" if request.working_directory else "")
        )
        step.log(f"$ {' '.join(argv)}")
        if spec.resume_session_id:
            why = "with a person's message" if spec.message else f": {spec.context}"
            step.log(f"resuming session {spec.resume_session_id} {why}")
        interactive = spec.message_at is not None  # a person waits on this turn: its reply goes as it is written
        interval = self._follow_interval or (INTERACTIVE_FOLLOW_INTERVAL_S if interactive else FOLLOW_INTERVAL_S)
        run = HarnessRun(self._runner, spec.handle, folder, step, progress, interval, push=interactive)
        try:
            progress.timing.mark_command()
            code = await run.run(argv, env, time_left(spec, started))
            progress.timing.mark_ended()
            result = await harness_files.read_result(self._runner, spec.handle, folder)
            if isinstance(result, str) and run.timed_out:  # killed before it wrote one
                result = progress.interrupted(result)
            step.reported_usage = progress.reported_usage() if isinstance(result, str) else result.usage
        except OSError as exc:  # the command does not exist or cannot start: the step failed
            step.log(f"harness error: {exc}")
            step.finish(StepOutcome.FAILED_ERROR, f"cannot start the harness: {exc}", usage=progress.reported_usage())
            return
        except BaseException:
            step.reported_usage = progress.reported_usage()  # canceled or crashed: keep what the events reported
            raise
        finally:
            await run.attach()  # a stop during these uploads keeps the usage reported
        if isinstance(result, str):
            summary = f"{result} (exit code {code}): {run.stderr_tail.strip()}".rstrip(": ")
            step.log(summary)
            step.finish(StepOutcome.FAILED_ERROR, summary, usage=step.reported_usage)
            return
        reached = reached_limit(spec, result, timed_out=run.timed_out)
        await self._after(spec, step, progress, result, stopped=reached is not None)
        judged = judge(result, request.answer_schema)
        if reached is not None:
            limit = await after_limit(self._runner, spec, reached, before, progress.session_id)
            judged = limited(spec, result, limit)
        self._finish(step, result, judged)

    async def _after(
        self, spec: AgentStepInput, step: StepContext, progress: Progress, result: HarnessResult, *, stopped: bool
    ) -> None:
        """
        Handle any result as the runner does: log it, feed the usage watch, keep its session files' paths.

        One interrupted fails the activity, so its next attempt resumes it, unless it was `stopped` at the step's limit.
        """
        progress.timings = progress.timing.timings(result, resumed=spec.resume_session_id is not None)
        for line in progress.timing.lines():
            step.log(line)
        if result.usage_windows.windows:
            step.log(f"usage windows: {result.usage_windows.summary()}")
        if self._on_usage is not None:  # the runner's usage watch: it pauses its pools at the reserve, or refused
            refusal = Refusal(result.limit_resets_at) if result.end == "rate_limited" else None
            await self._on_usage(result.usage_windows, refusal)
        progress.session_id = result.session_id or progress.session_id
        if progress.commands is not None and session_folder(spec) is not None:  # the skills of the home's clone
            commands = [c.model_dump(mode="json") for c in progress.commands]
            await step.report_commands(home(spec)[0], spec.harness.name, commands)
        step.harness_version, step.served_model = result.harness_version, result.served_model
        if result.harness_version or result.served_model:
            step.log(
                f"ran {spec.harness.name} {result.harness_version or '(version unknown)'}"
                f" on {result.served_model or '(model unknown)'}"
            )
        if result.end == "interrupted" and not stopped:
            msg = f"the {spec.stage_id} session was interrupted: {result.final_message}"
            raise ApplicationError(msg, progress.session_id, type=AGENT_INTERRUPTED, non_retryable=True)
        if result.session_id and result.session_files:
            try:
                await harness_files.record_session_files(
                    self._runner, spec.handle, result.session_id, result.session_files
                )
            except RunnerError as exc:
                step.log(f"cannot record session {result.session_id}'s files: {exc}")

    @staticmethod
    def _finish(step: StepContext, result: HarnessResult, judged: Judged) -> None:
        step.log(f"session ended {result.end}: {result.detail}")
        for denial in result.denied_tools:
            step.log(f"permission denied: {denial.tool_name} {json.dumps(denial.tool_input)[:500]}")
        if line := denied(result):
            step.log(line)
        step.finish(*judged, result.usage)
        if LIMIT_OUTPUT in judged[2]:
            step.log(judged[1])
        if result.end in {"answered", "command"} and step.result is not None:  # an interactive turn's reply, or notice
            step.result = step.result.model_copy(update={"final_message": final_text(step.scrub(result.final_message))})
