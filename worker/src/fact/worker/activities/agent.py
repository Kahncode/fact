"""
`agent_step`: run one agent session by the harness protocol in the run's sandbox, as a reported step.

The runner knows the protocol (`fact.core.harness_protocol`), never a harness: it writes the request, starts the
harness command through `Runner.exec` (`fact-harness <name>` of the run's factory version, `fact.core.fact_harness`),
heartbeats with the progress its events give, kills it on cancel, stores both transcripts, records the session files
its result names (for `save_session`), validates its structured answer and maps how the session ended to the step's
outcome (`fact.worker.activities.agent_outcome`).
"""

import asyncio
import json
from collections.abc import Awaitable, Callable, Mapping

from fact.core.activity_contract import AGENT_INTERRUPTED, AGENT_STEP, AgentStepInput
from fact.core.claude_usage import ClaudeUsage
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.fact_check import FACT_REF
from fact.core.fact_harness import FACT_HARNESSES, harness_command
from fact.core.factory_sha import UNKNOWN, factory_sha
from fact.core.harness_protocol import HarnessRequest, HarnessResult
from fact.core.types import Route, StepResult
from fact.worker import harness_files
from fact.worker.activities.agent_outcome import denied, judge
from fact.worker.activities.agent_prompt import Prompts, home
from fact.worker.factory_clone import is_factory_clone
from fact.worker.harness_session import HarnessRun, Progress
from fact.worker.reporting import StepContext, StepReporter
from fact.worker.routing import choose
from fact.worker.runners import Runner, RunnerError
from fact.worker.step_inputs import record_agent
from fact.worker.turn_timing import TurnTiming
from fact.worker.workspace_git import branch_heads, moved_warning
from temporalio import activity
from temporalio.exceptions import ApplicationError

__all__ = ["AgentActivities", "AgentStepInput"]

type HarnessCommand = Callable[[AgentStepInput, str], Awaitable[list[str]]]


class AgentActivities:
    """
    `runner` holds the run's workspace: the prompts are read from its clone, where the harness runs too.

    `secrets` is the environment the runner's pool supplies to harness commands (the OAuth token on `docker`), given
    to that command alone. `on_usage` is the runner's usage watch. `command` replaces the harness command (tests).
    """

    def __init__(  # noqa: PLR0913 - keyword-only options
        self,
        reporter: StepReporter,
        runner: Runner,
        on_usage: Callable[[ClaudeUsage], Awaitable[None]] | None = None,
        *,
        secrets: Mapping[str, str] | None = None,
        command: HarnessCommand | None = None,
        follow_interval: float | None = None,
    ) -> None:
        self._reporter = reporter
        self._runner = runner
        self._on_usage = on_usage
        self._secrets = dict(secrets or {})
        self._command = command or self._fact_harness
        self._follow_interval = follow_interval
        self._prompts = Prompts(runner, reporter)

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        route = choose(spec.stage_id, spec.stages, spec.defaults, spec.override)
        reporter = self._reporter.step(
            spec.run_id,
            spec.stage_id,
            StepExecutor.AGENT,
            spec.attempt,
            harness=route.harness,
            model=route.model,
            name=spec.prompt_name,
        )
        progress = Progress(spec.stage_id, TurnTiming(spec.message_at))
        progress.report()
        try:
            async with reporter as step:
                before = None if spec.writes else await branch_heads(self._runner, spec.handle)
                await self._run(spec, route, step, progress)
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
        return step.result.model_copy(update={"session_id": progress.session_id, "outputs": outputs})

    async def _fact_harness(self, spec: AgentStepInput, name: str) -> list[str]:
        """`fact-harness <name>`: the home clone's own in fact's repository, else of the factory SHA the worker runs."""
        if not spec.factory_prompts:
            repo, clone = home(spec)
            if await is_factory_clone(self._runner, spec.handle, repo, clone):
                return harness_command(name, factory_clone=clone)
        sha = factory_sha()
        return harness_command(name, ref=FACT_REF if sha == UNKNOWN else sha)

    async def _start(self, spec: AgentStepInput, route: Route, step: StepContext) -> tuple[HarnessRequest, str]:
        """Render the prompt, record the step's inputs and write the request; return it and the attempt's folder."""
        if route.harness not in FACT_HARNESSES:
            msg = (
                f"harness {route.harness!r} is not available on this worker; known: {', '.join(sorted(FACT_HARNESSES))}"
            )
            raise ApplicationError(msg, non_retryable=True)
        prompt, schema, values = await self._prompts.prompt(spec, await self._prompts.handoff(spec, step))
        await record_agent(step, spec, route, values, prompt)  # the step's Inputs
        isolation = "none" if self._runner.capabilities().isolation == "none" else "container"
        request = HarnessRequest(
            prompt=prompt,
            answer_schema=schema,
            model=route.model,
            tools=spec.allowed_tools,
            max_turns=spec.max_turns,
            resume_session_id=spec.resume_session_id,
            permission_mode=spec.permission_mode,
            isolation=isolation,
        )
        folder = harness_files.attempt_folder(self._runner, spec.handle, spec.stage_id, spec.attempt)
        try:
            await harness_files.prepare(self._runner, spec.handle, folder, request.model_dump_json())
        except RunnerError as exc:
            raise ApplicationError(str(exc)) from exc  # the runner's trouble: retried
        return request, folder

    async def _run(self, spec: AgentStepInput, route: Route, step: StepContext, progress: Progress) -> None:
        request, folder = await self._start(spec, route, step)
        argv = await self._command(spec, route.harness)
        env = harness_files.protocol_env(self._runner, folder) | self._secrets
        step.log(
            f"{spec.stage_id}: {route.harness} / {route.model}, prompt {spec.prompt_name!r}, cwd {spec.handle.root}"
        )
        step.log(f"$ {' '.join(argv)}")
        if spec.resume_session_id:
            why = "with a person's message" if spec.message else f": {spec.context}"
            step.log(f"resuming session {spec.resume_session_id} {why}")
        interval = {} if self._follow_interval is None else {"interval": self._follow_interval}
        run = HarnessRun(self._runner, spec.handle, folder, step, progress, **interval)
        try:
            code = await run.run(argv, env)
            result = await harness_files.read_result(self._runner, spec.handle, folder)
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
        await self._after(spec, step, progress, result)
        self._finish(step, result, request)

    async def _after(self, spec: AgentStepInput, step: StepContext, progress: Progress, result: HarnessResult) -> None:
        """Handle any result as the runner does: log it, feed the usage watch, keep its session files' paths."""
        progress.timing.model_ms = result.model_time_ms
        for line in progress.timing.lines():
            step.log(line)
        if result.usage_windows.windows:
            step.log(f"usage windows: {result.usage_windows.summary()}")
        if self._on_usage is not None:  # the runner's usage watch: it pauses its pools at the reserve
            await self._on_usage(result.usage_windows)
        progress.session_id = result.session_id or progress.session_id
        if result.end == "interrupted":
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
    def _finish(step: StepContext, result: HarnessResult, request: HarnessRequest) -> None:
        step.log(f"session ended {result.end}: {result.detail}")
        for denial in result.denied_tools:
            step.log(f"permission denied: {denial.tool_name} {json.dumps(denial.tool_input)[:500]}")
        if line := denied(result):
            step.log(line)
        outcome, summary, outputs = judge(result, request.answer_schema)
        step.finish(outcome, summary, outputs, result.usage)
