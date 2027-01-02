"""
`script_step`: run a project's `Script` step in the run's runner by the step protocol, as a reported step.

The script runs in the clone of `spec.repo`, or with `repo` None in the attempt's own folder, never in a factory
process: through `Runner.exec`, so on `docker` in the run's container. Its input is in `FACT_INPUT`, the run context
(`fact.core.step_protocol.RunContext`: the run, stage, attempt, project and task) in `FACT_CONTEXT`, its result goes
to `FACT_RESULT` and its events to `FACT_EVENTS` (`fact.worker.step_protocol`); stdout and stderr are the step's
log. The secrets its `env` names are filled from the pool's environment for that command alone and scrubbed from what
the step stores (`fact.worker.secrets`); one the machine lacks ends the step before the command starts, its names in
`outputs["missing_secrets"]`, a runner configuration error in the workflow. The exit code is the outcome: `0` passed, `2` `needs_human`, anything else (or a timeout) `failed_error`.
A command naming one of fact's SDK commands alone (`fact-check`) runs the copy the runner installed ahead for the
worker's fact version (`fact.worker.fact_tools`); without one the step fails `failed_error`, saying how to install it.

The result comes back as JSON data in `outputs["result"]`: the workflow validates it against the step's output model
(`fact.sdk.script`), which only it knows, and records `failed_error` on the step (`record_step_outcome`, by the
result's `step_id`) when it does not match. The events' outputs and notifications come back in
`outputs["outputs"]` and `outputs["notices"]` for the workflow to record and send; progress lines go to the log as
they are read. Its `usage` events, one per model call, are added up on the step whatever its outcome, a stop
included, with the model of the most calls as its `served_model`.
"""

import json
from collections import deque
from collections.abc import Callable, Mapping

from fact.core.activity_contract import SCRIPT_STEP
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.harness_protocol import MISSING_SECRETS_OUTPUT
from fact.core.payload_text import limit_text
from fact.core.step_inputs import ScriptStepInput
from fact.core.step_protocol import NEEDS_HUMAN_EXIT, RESULT_ENV, run_context
from fact.core.types import SUMMARY_MAX_BYTES, StepResult
from fact.sdk.runner_configuration import MissingSecretError
from fact.worker.fact_tools import FactToolMissingError, resolve
from fact.worker.reporting import StepContext, StepReporter
from fact.worker.runners import ExecExit, ExecLine, Runner, RunnerError
from fact.worker.secrets import fill_script, runner_secrets
from fact.worker.step_api import StepRuntime
from fact.worker.step_inputs import record_script
from fact.worker.step_protocol import (
    CONTEXT_FILE,
    EVENTS_FILE,
    RESULT_FILE,
    Events,
    parse_events,
    prepare_folder,
    protocol_env,
    step_folder,
    write_file,
)
from fact.worker.workspace_git import branch_heads, moved_warning
from fact.worker.workspace_read import read_text
from temporalio import activity
from temporalio.exceptions import ApplicationError

NOT_STARTED = 127
TAIL_LINES = 200  # the last output lines kept for the summary of a step that did not pass
NL = "\n"


class ScriptActivities:
    """`secrets` reads what the runner's pool supplies, from which the secrets a script names are filled."""

    def __init__(
        self, runner: Runner, reporter: StepReporter, secrets: Callable[[], Mapping[str, str]] = runner_secrets
    ) -> None:
        self._runner = runner
        self._reporter = reporter
        self._secrets = secrets

    @activity.defn(name=SCRIPT_STEP)
    async def script_step(self, spec: ScriptStepInput) -> StepResult:
        name = spec.name or spec.stage_id
        async with self._reporter.step(spec.run_id, spec.stage_id, StepExecutor.SHELL, spec.attempt, name=name) as step:
            before = None if spec.writes or spec.repo is None else await branch_heads(self._runner, spec.handle)
            await self._run(spec, step)
            if before is not None and (moved := moved_warning(before, await branch_heads(self._runner, spec.handle))):
                step.warn(moved)
        if step.result is None:
            msg = "step ended without a result"
            raise RuntimeError(msg)
        return step.result

    async def _run(self, spec: ScriptStepInput, step: StepContext) -> None:
        cwd = self._cwd(spec)
        folder = step_folder(self._runner, spec.handle, spec.stage_id, spec.attempt)
        try:
            await prepare_folder(self._runner, spec.handle, folder, json.dumps(spec.input))
            context = run_context(spec).model_dump_json()
            await write_file(self._runner, spec.handle, folder, CONTEXT_FILE, context)
        except RunnerError as exc:
            raise ApplicationError(str(exc)) from exc  # the runner's trouble: retried
        await record_script(step, spec)  # the step's Inputs
        try:
            own, step.held = fill_script(spec.env, self._secrets(), spec.stage_id)
        except MissingSecretError as exc:  # a runner configuration error: the workflow pauses the pool and waits
            step.log(str(exc))
            step.finish(StepOutcome.FAILED_ERROR, str(exc), {MISSING_SECRETS_OUTPUT: exc.names})
            return
        try:
            argv = await resolve(self._runner, spec.handle, spec.argv)
        except FactToolMissingError as exc:
            step.log(str(exc))
            step.finish(StepOutcome.FAILED_ERROR, limit_text(str(exc), SUMMARY_MAX_BYTES), {"exit_code": NOT_STARTED})
            return
        step.log(f"$ {' '.join(argv)}")
        tail: deque[str] = deque(maxlen=TAIL_LINES)
        env = own | protocol_env(self._runner, folder)
        try:
            code, timed_out = await self._exec(spec, argv, cwd or folder, env, step=step, tail=tail)
        except BaseException:  # stopped, or the runner failed: the models it called are paid for all the same
            await self._events(spec, folder, step)
            raise
        events = await self._events(spec, folder, step)
        outputs: dict[str, object] = {
            "exit_code": code,
            "outputs": [o.model_dump(mode="json") for o in events.outputs],
            "notices": [n.model_dump(mode="json") for n in events.notices],
        }
        if timed_out:
            step.finish(StepOutcome.FAILED_ERROR, _summary(f"timed out after {spec.timeout_s:.0f} s", tail), outputs)
        elif code == NEEDS_HUMAN_EXIT:
            step.finish(StepOutcome.NEEDS_HUMAN, _summary("needs you (exit code 2)", tail), outputs)
        elif code != 0:
            step.finish(StepOutcome.FAILED_ERROR, _summary(f"exited with {code}", tail), outputs)
        elif events.errors:
            step.finish(StepOutcome.FAILED_ERROR, NL.join(events.errors), outputs)
        else:
            await self._passed(spec, folder, step, events, outputs)

    async def _passed(
        self, spec: ScriptStepInput, folder: str, step: StepContext, events: Events, outputs: dict[str, object]
    ) -> None:
        """Finish a script that exited 0: `passed` with its result, unless the result it owes is missing or no JSON."""
        try:
            text = await read_text(self._runner, spec.handle, folder, RESULT_FILE)
            result = None if text is None or not text.strip() else json.loads(text)
        except (RunnerError, UnicodeDecodeError, ValueError) as exc:
            step.log(f"{RESULT_ENV}: {exc}")
            step.finish(StepOutcome.FAILED_ERROR, limit_text(f"{RESULT_ENV} is no JSON: {exc}", 500), outputs)
            return
        if result is None and spec.wants_result:
            step.finish(StepOutcome.FAILED_ERROR, f"exited 0 without writing the result to {RESULT_ENV}", outputs)
            return
        summary = events.progress[-1] if events.progress else ""  # `finish` cuts it, once scrubbed
        step.finish(StepOutcome.PASSED, summary, {**outputs, "result": result})

    def _cwd(self, spec: ScriptStepInput) -> str | None:
        """Return the clone it runs in (the runner's path), or None to run it in the attempt's folder."""
        if spec.repo is None:
            return None
        path = spec.handle.repos.get(spec.repo)
        if path is None:
            msg = f"repository {spec.repo!r} is not in the workspace"
            raise ApplicationError(msg, non_retryable=True)
        return path

    async def _exec(  # noqa: PLR0913 - the command and where its output goes
        self,
        spec: ScriptStepInput,
        argv: list[str],
        cwd: str,
        env: dict[str, str],
        *,
        step: StepContext,
        tail: deque[str],
    ) -> tuple[int, bool]:
        code, timed_out = -1, False
        try:
            stream = self._runner.exec(spec.handle, argv, cwd=cwd, env=env, timeout=spec.timeout_s)
            async for item in stream:
                if isinstance(item, ExecLine):
                    step.log(item.text)
                    tail.append(step.scrub(item.text))  # before the summary cuts it: part of a secret matches none
                elif isinstance(item, ExecExit):
                    code, timed_out = item.exit_code, item.timed_out
        except OSError as exc:  # the program does not exist or cannot start: the step failed
            step.log(str(exc))
            tail.append(step.scrub(str(exc)))
            return NOT_STARTED, False
        return code, timed_out

    async def _events(self, spec: ScriptStepInput, folder: str, step: StepContext) -> Events:
        """Read what the script recorded: its progress and errors go to the log, its models' usage on the step."""
        try:
            text = await read_text(self._runner, spec.handle, folder, EVENTS_FILE)
        except (RunnerError, UnicodeDecodeError) as exc:
            events = Events(errors=[f"cannot read the events: {exc}"])
        else:
            events = parse_events(step.scrub(text or ""))  # before an error quotes part of a value
        for line in events.progress:
            step.log(f"progress: {line}")
        for error in events.errors:
            step.log(error)
        step.reported_usage = events.usage()
        step.runtime = StepRuntime(served_model=events.main_model())
        return events


def _summary(reason: str, tail: deque[str]) -> str:
    """Say why the script did not pass, with the end of its output, already scrubbed: a cut one matches no secret."""
    header = limit_text(f"{reason}{NL}", SUMMARY_MAX_BYTES // 4)
    room = SUMMARY_MAX_BYTES - len(header.encode("utf-8"))
    text = NL.join(tail).encode("utf-8")[-room:].decode("utf-8", errors="ignore")
    return header + text
