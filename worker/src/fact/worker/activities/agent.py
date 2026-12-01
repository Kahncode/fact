"""`agent_step`: run a coding agent on a rendered project prompt in the run's workspace, as a reported step."""

import asyncio
import json
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from string import Template
from typing import Any

from fact.core.activity_contract import AGENT_INTERRUPTED, AGENT_STEP, AgentStepInput
from fact.core.claude_usage import LIMIT_FALLBACK, ClaudeUsage
from fact.core.enums import StepKind, StepOutcome
from fact.core.factory_project import factory_root
from fact.core.types import Route, StepResult, WorkspaceHandle
from fact.core.usage_reserve import CLAUDE_ACCOUNT
from fact.worker.harnesses import Harness, HarnessError, HarnessRequest, HarnessResult
from fact.worker.harnesses.claude_code_usage import StreamUsage
from fact.worker.heartbeats import report
from fact.worker.prompts import (
    SDK_API,
    PromptError,
    extend_schema,
    merge_schema,
    prompt_file,
    render,
    render_resume,
    schema_file,
    sdk_api_text,
    variables,
)
from fact.worker.reporting import TRANSCRIPT_NAME, StepContext, StepReporter
from fact.worker.routing import choose
from fact.worker.runners import Runner, RunnerError
from fact.worker.step_inputs import record_agent
from fact.worker.turn_timing import TurnTiming
from fact.worker.workspace_git import branch_heads, moved_warning
from fact.worker.workspace_read import read_text
from temporalio import activity
from temporalio.exceptions import ApplicationError

OUTPUTS_MAX_BYTES = 64 * 1024  # outputs travel in the Temporal payload; anything bigger belongs in an artifact
__all__ = ["AgentActivities", "AgentStepInput"]

# where a factory run's prompts come from (`AgentStepInput.factory_prompts`): the worker's own checkout, its version
FACTORY_HOME = factory_root()
MAX_TURNS_REASONS = frozenset({"error_max_turns"})  # harness stop reasons meaning the turn limit was hit


class _Progress:
    """
    Counts assistant turns from the harness's message stream and keeps the session id, for the worker's heartbeats.

    Both go to the heartbeats as `(progress, session_id)`: the session id lets the workflow resume the session if
    this worker dies (see AGENT_INTERRUPTED). It also keeps the usage the messages reported, recorded if the session
    is cut short before its final report.

    Claude Code can send one `assistant` message per content block, all with the same `message.id`, so a turn is a
    distinct id; a message without one counts on its own.
    """

    def __init__(self, stage_id: str, timing: TurnTiming | None = None) -> None:
        self.stage_id = stage_id
        self.timing = timing or TurnTiming(None)
        self.turns = 0
        self.session_id: str | None = None
        self.stream = StreamUsage()
        self._last_id: object = None

    def on_message(self, message: dict[str, Any]) -> None:
        if isinstance(sid := message.get("session_id"), str):
            self.session_id = sid
        self.stream.add(message)
        self.timing.on_message(message)
        if message.get("type") == "assistant":
            self._count(message)
        self.report()

    def report(self) -> None:
        report(f"{self.stage_id}: {self.turns} turns", self.session_id)

    def _count(self, message: dict[str, Any]) -> None:
        inner = message.get("message")
        message_id = inner.get("id") if isinstance(inner, dict) else None
        if message_id is None or message_id != self._last_id:
            self.turns += 1
        self._last_id = message_id


def _denied(result: HarnessResult) -> str:
    """One line naming the tool calls the harness refused, or "" when there were none."""
    if not result.permission_denials:
        return ""
    names = sorted({d.tool_name for d in result.permission_denials})
    return f"{len(result.permission_denials)} tool calls denied ({', '.join(names)})"


def judge(result: HarnessResult) -> tuple[StepOutcome, str, dict[str, Any]]:
    """
    Outcome, summary and outputs of an agent session, from its structured final answer rather than its exit code.

    `passed` needs `status: done`; `blocked` is `needs_human`; no structured answer, a harness error or oversized
    outputs is `failed_error`; the turn limit is `stopped_by_monitor`. Denied tool calls are noted in the summary.
    """
    answer = result.structured_output
    denied = _denied(result)
    if result.stop_reason in MAX_TURNS_REASONS:
        outcome, summary = StepOutcome.STOPPED_BY_MONITOR, result.final_message
    elif result.is_error:
        outcome, summary = StepOutcome.FAILED_ERROR, result.final_message
    elif answer is None:
        outcome, summary = (
            StepOutcome.FAILED_ERROR,
            f"the agent ended without a structured answer: {result.final_message}",
        )
    elif answer.get("status") == "done":
        outcome, summary = StepOutcome.PASSED, str(answer.get("summary") or result.final_message)
    else:
        outcome = StepOutcome.NEEDS_HUMAN
        summary = str(answer.get("blocker") or answer.get("summary") or result.final_message)
    outputs = dict(answer or {})
    if (size := len(json.dumps(outputs).encode("utf-8"))) > OUTPUTS_MAX_BYTES:
        outputs = {}
        if outcome == StepOutcome.PASSED:
            outcome = StepOutcome.FAILED_ERROR
            summary = f"structured answer is {size} bytes, over the {OUTPUTS_MAX_BYTES} byte limit"
    if denied:
        outputs["permission_denials"] = [d.model_dump() for d in result.permission_denials]
        if outcome != StepOutcome.PASSED:
            summary = f"{summary}\n\n{denied}"
    return outcome, summary, outputs


def rate_limited(result: HarnessResult, session_id: str | None, now: datetime) -> tuple[str, dict[str, Any]]:
    """Summary and outputs (`resume_at` ISO, `session_id`) of a session the usage limit refused."""
    resume_at = result.usage_windows.resume_at(1.0)
    if resume_at is None or resume_at <= now:
        resume_at = now + LIMIT_FALLBACK
    summary = f"usage limit until {resume_at.isoformat()}: {result.final_message}"
    return summary, {"resume_at": resume_at.isoformat(), "session_id": result.session_id or session_id}


def _non_retryable(exc: Exception) -> ApplicationError:
    return ApplicationError(str(exc), type=type(exc).__name__, non_retryable=True)


class AgentActivities:
    """`runner` holds the run's workspace: the prompts are read from its clone, where the harness runs too."""

    def __init__(
        self,
        harnesses: Mapping[str, Harness],
        reporter: StepReporter,
        runner: Runner,
        on_usage: Callable[[ClaudeUsage], Awaitable[None]] | None = None,
    ) -> None:
        self._harnesses = dict(harnesses)
        self._reporter = reporter
        self._runner = runner
        self._on_usage = on_usage

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        route = choose(spec.stage_id, spec.stages, spec.defaults, spec.override)
        reporter = self._reporter.step(
            spec.run_id,
            spec.stage_id,
            StepKind.AGENT,
            spec.attempt,
            harness=route.harness,
            model=route.model,
            name=spec.prompt_name,
        )
        progress = _Progress(spec.stage_id, TurnTiming(spec.message_at))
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
        return step.result.model_copy(update={"session_id": progress.session_id})

    async def _run(self, spec: AgentStepInput, route: Route, step: StepContext, progress: _Progress) -> None:
        harness = self._harness(route.harness)
        prompt, schema, values = await self._prompt(spec, await self._handoff(spec, step))
        await record_agent(step, spec, route, values, prompt)  # the step's Inputs
        root = spec.handle.root
        transcript = step.log_path.with_name(TRANSCRIPT_NAME)
        request = HarnessRequest(
            prompt=prompt,
            handle=spec.handle,
            model=route.model,
            max_turns=spec.max_turns,
            permission_mode=spec.permission_mode,
            allowed_tools=spec.allowed_tools,
            output_schema=schema,
            resume_session_id=spec.resume_session_id,
        )
        step.log(f"{spec.stage_id}: {route.harness} / {route.model}, prompt {spec.prompt_name!r}, cwd {root}")
        if spec.resume_session_id:
            why = "with a person's message" if spec.message else f": {spec.context}"
            step.log(f"resuming session {spec.resume_session_id} {why}")
        try:
            result = await harness.run(request, transcript, progress.on_message)
            step.reported_usage = result.usage  # kept if the step is cancelled before `_finish`
        except HarnessError as exc:
            step.log(f"harness error: {exc}")
            step.finish(StepOutcome.FAILED_ERROR, str(exc), usage=progress.stream.usage())
            return
        except BaseException:
            step.reported_usage = progress.stream.usage()  # cancelled or crashed: keep what the messages reported
            raise
        finally:
            if transcript.exists():
                await step.attach_transcript(transcript)
        for line in progress.timing.lines():
            step.log(line)
        if result.usage_windows.windows:
            step.log(f"usage windows: {result.usage_windows.summary()}")
        if self._on_usage is not None:  # the runner's account: read again, reported, its slots advertised
            await self._on_usage(result.usage_windows)
        elif result.usage_windows.windows:
            await self._reporter.report_usage(CLAUDE_ACCOUNT, result.usage_windows)
        self._finish(step, result, progress.session_id)

    @staticmethod
    def _finish(step: StepContext, result: HarnessResult, session_id: str | None) -> None:
        for i, part in enumerate(result.parts, 1):
            cost = "unknown" if part.cost_usd is None else f"${part.cost_usd:.4f}"
            step.log(f"result {i}/{len(result.parts)}: {part.stop_reason}, {part.num_turns} turns, session cost {cost}")
        peak = result.usage.peak_context_tokens
        step.log(
            f"stop reason {result.stop_reason}, {result.num_turns} turns, peak context {peak} tokens,"
            f" exit code {result.exit_code}"
        )
        for denial in result.permission_denials:
            step.log(f"permission denied: {denial.tool_name} {json.dumps(denial.tool_input)[:500]}")
        if result.rate_limited:
            summary, outputs = rate_limited(result, session_id, datetime.now(UTC))
            step.log(summary)
            step.finish(StepOutcome.RATE_LIMITED, summary, outputs, result.usage)
            return
        outcome, summary, outputs = judge(result)
        step.finish(outcome, summary, outputs, result.usage)

    def _harness(self, name: str) -> Harness:
        harness = self._harnesses.get(name)
        if harness is None:
            msg = f"harness {name!r} is not available on this worker; known: {', '.join(sorted(self._harnesses))}"
            raise ApplicationError(msg, non_retryable=True)
        return harness

    async def _handoff(self, spec: AgentStepInput, step: StepContext) -> str:
        """Return the handoff note of a stopped run of this task for `$handoff`; "" if there is none or it is unreadable."""
        if not spec.handoff_ref:
            return ""
        note = await self._reporter.download_text(spec.handoff_ref)
        step.log(f"handoff note {spec.handoff_ref}: {'unavailable, left out' if note is None else 'in $handoff'}")
        return note or ""

    async def _prompt(self, spec: AgentStepInput, handoff: str = "") -> tuple[str, dict[str, Any], dict[str, str]]:
        """
        Return the rendered prompt, the output schema and the values it was made from.

        Both files come from the home's `.fact/prompts/`, or, for a factory run, the factory's own (`_read_prompt`).
        `$sdk_api` is filled only in a prompt that names it, and recorded as a note: the snapshot is the SDK's.
        """
        try:
            schema_path = schema_file(spec.prompt_name)  # a resumed session still owes the original answer
            schema = merge_schema(await self._read_prompt(spec, schema_path), schema_path)
            if spec.output_schema is not None:
                schema = extend_schema(schema, spec.output_schema, f"the {spec.stage_id} step's output schema")
            if spec.resume_session_id:
                prompt = spec.context if spec.message else render_resume(spec.context)
                return prompt, schema, {"context": spec.context}
            template = await self._template(spec)
            values = variables(spec.task, spec.context, spec.handle.root, spec.stage_id, handoff)
            if SDK_API in Template(template).get_identifiers():
                snapshot = sdk_api_text()
                prompt = render(template, {**values, SDK_API: snapshot})
                values[SDK_API] = f"(fact's SDK API snapshot, {len(snapshot)} characters, in the prompt)"
            else:
                prompt = render(template, values)
        except PromptError as exc:
            raise _non_retryable(exc) from exc
        return prompt, schema, values

    async def _template(self, spec: AgentStepInput) -> str:
        template = await self._read_prompt(spec, prompt_file(spec.prompt_name))
        if template is None:
            where = FACTORY_HOME if spec.factory_prompts else spec.home_repo or next(iter(spec.handle.repos), None)
            msg = f"prompt {spec.prompt_name!r} not found at {prompt_file(spec.prompt_name)} in {where}"
            raise PromptError(msg)
        return template

    async def _read_prompt(self, spec: AgentStepInput, relative: str) -> str | None:
        """Read a prompt file: the factory's own for a factory run, else the home repository's in the workspace."""
        if spec.factory_prompts:
            path = Path(FACTORY_HOME, *PurePosixPath(relative).parts)
            try:
                return await asyncio.to_thread(path.read_text, encoding="utf-8")
            except FileNotFoundError:
                return None
            except (OSError, UnicodeDecodeError) as exc:
                msg = f"cannot read {path}: {exc}"
                raise PromptError(msg) from exc
        repos = spec.handle.repos
        name = spec.home_repo or next(iter(repos), None)
        if name is None or name not in repos:
            msg = f"home repository {name!r} is not in the workspace"
            raise ApplicationError(msg, non_retryable=True)
        return await self._read(spec.handle, repos[name], relative)

    async def _read(self, handle: WorkspaceHandle, repo: str, relative: str) -> str | None:
        try:
            return await read_text(self._runner, handle, repo, relative)
        except (RunnerError, UnicodeDecodeError) as exc:
            msg = f"cannot read {relative} in {repo}: {exc}"
            raise PromptError(msg) from exc
