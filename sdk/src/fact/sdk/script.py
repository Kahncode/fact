"""
The `Script` step type: a project's own step, a command in its repository run in the run's runner.

```python
class Standard(Workflow):
    deploy = Script("Deploy preview", run=["uv", "run", ".fact/steps/deploy.py"],
                    input=DeployIn, output=DeployOut, max_duration="40m")

    async def steps(self) -> None:
        result = await self.deploy(DeployIn(env="dev"))  # a DeployOut
```

A call runs the `script_step` activity in the run's runner, never in a factory process, by the step protocol
(`docs/guides/script-steps.md`, Step protocol): the input as JSON in the file `FACT_INPUT` names, the run context (the
run, stage, attempt, project and task, given by the framework: the workflow passes nothing for it) in `FACT_CONTEXT`,
the result the script writes to `FACT_RESULT`, validated here against `output`, and its events in `FACT_EVENTS`, whose
outputs join the run's and whose notifications are sent. Exit code `0` passes, `2` ends the run `needs_human`,
anything else ends it `failed`, and so does a result that does not match `output`, which is recorded on the step too
(`record_step_outcome`).

It runs in the home repository's clone, so `run` names files of the repository; `workspace=False` runs it in the
runner without a checkout, in the step's own folder of the run's workspace (`Run.runner()`: prepared with the checkout
when a stage of the workflow needs one, else without repositories). A script in the clone `writes` by default: it
ends with a checkpoint, whatever its outcome, pushing what it committed (`fact.sdk.checkpoints`); `writes=False`
declares it read-only (a branch head it moved is a warning on its step), and `workspace=False` never writes.
`max_duration` (a `timedelta`, or a string such as
`"40m"`, `"2h"`, `"90s"`) is the step's limit.

A script with an effect outside its sandbox (a deploy, a message) declares `external=True` and how it runs in a dry
run (`fact.sdk.dry_runs`), which `fact.sdk.check` requires: `dry="self"` runs it with `dry: true` in its run context
(`FACT_CONTEXT`), for it to handle; `dry=<output>` (the `output` model, or its data) skips it and returns that output.
A script that is not external runs as usual in a dry run: its effects stay in the sandbox.

`env` gives the command, and it alone, variables of its own: a string, or `secret(name)`, a secret by its name, as a
harness's `env` does. The runner fills it when it starts the command and scrubs it from what the step stores; one the
machine lacks is a `MissingSecretError` (`fact.sdk.runner_configuration`), raised before the command starts.
"""

import re
from collections.abc import Mapping, Sequence
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Literal, cast

from pydantic import BaseModel, ValidationError
from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import RECORD_STEP_OUTCOME, SCRIPT_STEP
    from fact.core.activity_specs import spec_for
    from fact.core.enums import NotificationType, StepExecutor, StepOutcome
    from fact.core.git_inputs import StepChangesInput
    from fact.core.harness_spec import ENV_NAME, Secret
    from fact.core.payload_text import limit_text
    from fact.core.step_inputs import ScriptStepInput, StepNotice, StepOutcomeInput
    from fact.core.step_protocol import CONTEXT_ENV, EVENTS_ENV, INPUT_ENV, RESULT_ENV
    from fact.core.types import SUMMARY_MAX_BYTES, RunOutput, StepResult
    from fact.sdk.checkpoints import wip_message
    from fact.sdk.outcomes import RunEnded, step_ended
    from fact.sdk.runner_configuration import script_configuration_error
    from fact.sdk.steps import Step

if TYPE_CHECKING:
    from fact.sdk.run import Run

REPORT_SLACK = timedelta(seconds=60)  # on top of the script's own limit, for writing its input and reporting the step
_DURATION = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([smhd])\s*$")
_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}
DRY_SELF = "self"  # `Script(dry=...)`: the script runs in a dry run and handles it itself
PROTOCOL_ENV = frozenset({INPUT_ENV, CONTEXT_ENV, RESULT_ENV, EVENTS_ENV})  # the framework's, never a script's `env`
DrySetting = Literal["self"] | BaseModel | dict[str, Any] | None


def parse_duration(value: timedelta | str) -> timedelta:
    """Return `value` as a `timedelta`: one already, or a number and a unit, `s`, `m`, `h` or `d` (`"40m"`)."""
    if isinstance(value, timedelta):
        duration = value
    else:
        match = _DURATION.match(value)
        if match is None:
            msg = f"max_duration {value!r}: write a number and a unit, s, m, h or d, such as '40m'"
            raise ValueError(msg)
        duration = timedelta(**{_UNITS[match[2]]: float(match[1])})
    if duration <= timedelta(0):
        msg = f"max_duration {value!r} must be positive"
        raise ValueError(msg)
    return duration


def _environment(label: str, env: Mapping[str, str | Secret] | None) -> dict[str, str | Secret]:
    """Return a script's `env`, checked: each name a variable's, none of the protocol's, each value a string or a secret."""
    own = dict(env or {})
    for name, value in own.items():
        if not isinstance(name, str) or re.fullmatch(ENV_NAME, name) is None or name in PROTOCOL_ENV:
            msg = f"Script {label!r}: `env` cannot set {name!r}: name a variable that is not one of the step protocol's"
            raise ValueError(msg)
        if not isinstance(value, (str, Secret)):  # its type alone: the value may be sensitive
            msg = f"Script {label!r}: `env` {name} is a string or `secret(name)`, not {type(value).__name__}"
            raise TypeError(msg)
    return own


class Script[I: BaseModel, O: BaseModel | None = None](Step):
    """
    A command of the project's repository, run in the run's runner by the step protocol.

    `O` is what a call returns: the `output` model, None for a script that declares none.
    """

    def __init__(  # noqa: PLR0913 - the step's options, each a keyword
        self,
        label: str,
        *,
        run: Sequence[str],
        input: type[I] | None = None,  # noqa: A002 - the protocol's name
        output: type[O] | None = None,
        max_duration: timedelta | str | None = None,
        workspace: bool = True,
        writes: bool = True,
        external: bool = False,
        dry: DrySetting = None,
        env: Mapping[str, str | Secret] | None = None,
        description: str | None = None,
        folded: bool = False,
        hidden_until_started: bool = False,
    ) -> None:
        super().__init__(
            label,
            StepExecutor.SHELL,
            description=description,
            folded=folded,
            hidden_until_started=hidden_until_started,
        )
        if not run or any(not isinstance(arg, str) for arg in run):
            msg = f"Script {label!r}: `run` is the command's argv, a non-empty list of strings"
            raise TypeError(msg)
        self.argv = list(run)
        self.env = _environment(label, env)
        self.input = input
        self.output = output
        self.max_duration = parse_duration(max_duration or spec_for(SCRIPT_STEP).max_duration - REPORT_SLACK)
        self.workspace = workspace
        self.writes = writes and workspace  # without a checkout there is nothing to push
        self.needs_workspace = workspace
        self.needs_runner = not workspace
        if dry is not None and dry != DRY_SELF and not isinstance(dry, (BaseModel, dict)):
            msg = f"Script {label!r}: `dry` is 'self' or an output (the `output` model, or its data), not {dry!r}"
            raise TypeError(msg)
        self.external = external
        self.dry = dry

    def dry_output(self) -> O | None:
        """Return the output a dry run gets instead of running it (`dry=<output>`), validated against `output`."""
        if self.output is None:
            return None
        value = self.dry.model_dump() if isinstance(self.dry, BaseModel) else self.dry
        return self._validated(self.output, value)

    @staticmethod
    def _validated(output: type[O], value: object) -> O:
        """Validate `value` against the `output` model (`O` is None only where the step declares none)."""
        return cast("O", cast("type[BaseModel]", output).model_validate(value))

    def _skipped_when_dry(self, run: Run) -> bool:
        """Whether a dry run skips it: external, with an output to return instead (`dry=<output>`)."""
        return run.input.dry and self.external and self.dry != DRY_SELF

    async def run_on(self, run: Run, value: I | dict[str, Any] | None = None) -> O:
        """Run the script on `value` (the `input` model) and return its result as the `output` model, None without one."""
        result, step = await self.step(run, self._input(value))
        if step.outcome != StepOutcome.PASSED:
            raise RunEnded(step_ended(run, self.id, step))
        return cast("O", result)  # a passed step's result is an `output`; without one, `O` is None

    async def step(self, run: Run, data: dict[str, Any]) -> tuple[O | None, StepResult]:
        """
        Run one attempt on `data` (the input as JSON data) and return its result, validated, with the step.

        It records the step's outputs and sends its notifications; a result that does not match `output` makes the
        step `failed_error`, in its record too. A secret of `env` the machine lacks raises `MissingSecretError`. A dry run skips an external script with a `dry` output: it returns
        that output and a passed step, recording nothing.
        """
        if self._skipped_when_dry(run):
            return self.dry_output(), StepResult(outcome=StepOutcome.PASSED, summary=f"{self.id}: skipped in a dry run")
        await run.pool_holds.before_step()  # a paused pool holds the run here
        handle = await run.workspace() if self.workspace else await run.runner()
        since = await run.checkpoints.heads() if self.writes else None  # for what the step changed
        spec = ScriptStepInput(
            run_id=run.input.run_id,
            stage_id=self.id,
            attempt=run.next_attempt(self.id),
            project=run.input.project,
            task=run.input.task,
            handle=handle,
            argv=self.argv,
            env=self.env,
            input=data,
            repo=self._repo(run) if self.workspace else None,
            timeout_s=self.max_duration.total_seconds(),
            wants_result=self.output is not None,
            name=self.label,
            writes=self.writes,
            dry=run.input.dry and self.external,  # `dry="self"`: it handles it
        )
        ended: StepResult | None = None  # None when the activity raised: failed, or the run stopped
        try:
            reported = await run.activity(SCRIPT_STEP, spec, StepResult, max_duration=self.max_duration + REPORT_SLACK)
            ended = reported
        finally:
            if self.writes:  # its uncommitted work is committed first, as WIP, passed or not
                wip = wip_message(self.id, spec.attempt, ended, stopped=run.stop_requested())
                changes = (
                    None if since is None else StepChangesInput(stage_id=self.id, attempt=spec.attempt, since=since)
                )
                await run.checkpoints.checkpoint(wip=wip, changes=changes)
        if self.writes:
            reported = await run.checkpoints.record_changes(reported)
        for output in reported.outputs.get("outputs", []):
            await run.lifecycle.record_output(RunOutput.model_validate(output))
        for number, notice in enumerate(reported.outputs.get("notices", []), start=1):
            note = StepNotice.model_validate(notice)
            key = f"{self.id}-{spec.attempt}-{number}"
            await run.human.notify(NotificationType.STEP_NOTICE, note.title, note.body, note.link, key=key)
        result, step = self.parse(reported)
        if step.outcome != reported.outcome:
            await self._correct(run, step)
        run.human.note_outcome(self.id, spec.attempt, step.outcome)
        if (error := script_configuration_error(step, self.id)) is not None:
            raise error
        return result, step

    def parse(self, step: StepResult) -> tuple[O | None, StepResult]:
        """Validate a passed step's result against `output`; one that does not match makes the step `failed_error`."""
        if self.output is None or step.outcome != StepOutcome.PASSED:
            return None, step
        try:
            return self._validated(self.output, step.outputs.get("result")), step
        except ValidationError as exc:
            summary = limit_text(f"{self.id}'s result does not match {self.output.__name__}: {exc}", SUMMARY_MAX_BYTES)
            outputs = {**step.outputs, "error": summary}
            return None, step.model_copy(
                update={"outcome": StepOutcome.FAILED_ERROR, "summary": summary, "outputs": outputs}
            )

    @staticmethod
    async def _correct(run: Run, step: StepResult) -> None:
        """Record the outcome the workflow gave the step in its row, which the activity reported `passed`."""
        if step.step_id is None:
            return  # the activity could not create the row: there is nothing to correct
        spec = StepOutcomeInput(
            run_id=run.input.run_id, step_id=step.step_id, outcome=step.outcome, outputs=step.outputs
        )
        await run.record(RECORD_STEP_OUTCOME, spec)

    def _input(self, value: BaseModel | dict[str, Any] | None) -> dict[str, Any]:
        """Return the input as JSON data, validated against `input` when the step declares one."""
        if self.input is not None:
            value = value if isinstance(value, self.input) else self.input.model_validate(value or {})
        if value is None:
            return {}
        if isinstance(value, BaseModel):
            return value.model_dump(mode="json")
        return dict(value)

    @staticmethod
    def _repo(run: Run) -> str | None:
        """Return the repository it runs in: the home repository, else the first; None in a run without any."""
        names = [r.full_name for r in run.input.repos]
        home = run.input.home_repo
        return home if home in names else next(iter(names), None)
