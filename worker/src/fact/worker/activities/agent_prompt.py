"""An agent step's prompt and answer schema: rendered from the home repository's `.fact/prompts/`, or the factory's."""

import asyncio
from pathlib import Path, PurePosixPath
from string import Template
from typing import Any

from fact.core.factory_project import factory_root
from fact.core.step_inputs import AgentStepInput
from fact.core.types import WorkspaceHandle
from fact.worker.prompts import (
    SDK_API,
    PromptError,
    extend_schema,
    first_prompt,
    merge_schema,
    prompt_file,
    render_resume,
    schema_file,
    sdk_api_text,
    variables,
)
from fact.worker.reporting import StepContext, StepReporter
from fact.worker.runners import Runner, RunnerError
from fact.worker.workspace_read import read_text
from temporalio.exceptions import ApplicationError

# where a factory run's prompts come from (`AgentStepInput.factory_prompts`): the worker's own checkout, its version
FACTORY_HOME = factory_root()


def non_retryable(exc: Exception) -> ApplicationError:
    return ApplicationError(str(exc), type=type(exc).__name__, non_retryable=True)


class Prompts:
    """
    `runner` holds the run's workspace, whose clones the prompts are read from.

    `base_root`: the version's combined `.fact/` (its folder) when it extends a base (`extends`): a prompt the home's
    clone lacks is its base's, read there on the runner, so a project file still replaces the base's.
    """

    def __init__(self, runner: Runner, reporter: StepReporter, base_root: Path | None = None) -> None:
        self._runner = runner
        self._reporter = reporter
        self._base_root = base_root

    async def handoff(self, spec: AgentStepInput, step: StepContext) -> str:
        """Return the handoff note of the task's last run for the task block; "" if there is none or it is unreadable."""
        if not spec.handoff_ref:
            return ""
        note = await self._reporter.download_text(spec.handoff_ref)
        step.log(f"handoff note {spec.handoff_ref}: {'unavailable, left out' if note is None else 'in the task block'}")
        return note or ""

    async def prompt(self, spec: AgentStepInput, handoff: str = "") -> tuple[str, dict[str, Any], dict[str, str]]:
        """
        Return the rendered prompt, the output schema and the values it was made from.

        Both files come from the home's `.fact/prompts/`, or, for a factory run, the factory's own (`_read_prompt`).
        A new session's prompt starts with the task block (`first_prompt`); a resumed one already has it. `$sdk_api` is
        filled only in a prompt that names it, and recorded as a note: the snapshot is the SDK's.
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
            values = variables(spec.context, spec.handle.root, spec.stage_id)
            if SDK_API in Template(template).get_identifiers():
                snapshot = sdk_api_text()
                prompt = first_prompt(template, {**values, SDK_API: snapshot}, spec.task, handoff)
                values[SDK_API] = f"(fact's SDK API snapshot, {len(snapshot)} characters, in the prompt)"
            else:
                prompt = first_prompt(template, values, spec.task, handoff)
        except PromptError as exc:
            raise non_retryable(exc) from exc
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
            return await read_local(Path(FACTORY_HOME), relative)
        name, repo = home(spec)
        found = await self._read(spec.handle, repo, relative, name)
        if found is None and self._base_root is not None:
            return await read_local(self._base_root, relative)
        return found

    async def _read(self, handle: WorkspaceHandle, repo: str, relative: str, name: str) -> str | None:
        try:
            return await read_text(self._runner, handle, repo, relative)
        except (RunnerError, UnicodeDecodeError) as exc:
            msg = f"cannot read {relative} in {name}: {exc}"
            raise PromptError(msg) from exc


async def read_local(root: Path, relative: str) -> str | None:
    """Read a `.fact/` file of this machine (`relative` posix, under `root`); None when it is not there."""
    path = Path(root, *PurePosixPath(relative).parts)
    try:
        return await asyncio.to_thread(path.read_text, encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        msg = f"cannot read {path}: {exc}"
        raise PromptError(msg) from exc


def home(spec: AgentStepInput) -> tuple[str, str]:
    """Return the home repository's full name and clone path; a non-retryable error when the workspace lacks it."""
    repos = spec.handle.repos
    name = spec.home_repo or next(iter(repos), None)
    if name is None or name not in repos:
        msg = f"home repository {name!r} is not in the workspace"
        raise ApplicationError(msg, non_retryable=True)
    return name, repos[name]
