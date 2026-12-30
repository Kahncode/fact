"""An agent step's prompt and answer schema: rendered from the home repository's `.fact/prompts/`, or fact's own."""

import asyncio
from pathlib import Path, PurePosixPath
from string import Template
from typing import Any, NamedTuple

from fact.core.shared_prompts import shared_placeholders
from fact.core.step_inputs import AgentStepInput
from fact.core.types import WorkspaceHandle
from fact.worker.prompts import (
    SDK_API,
    PromptError,
    extend_schema,
    first_prompt,
    merge_schema,
    missing_shared,
    prompt_file,
    render_resume,
    schema_file,
    sdk_api_text,
    shared_path,
    variables,
)
from fact.worker.reporting import StepContext, StepReporter
from fact.worker.runners import Runner, RunnerError
from fact.worker.workspace_read import read_text
from temporalio.exceptions import ApplicationError


class Rendered(NamedTuple):
    """An agent step's rendered prompt, its answer schema, the values it was made from, and its instructions if any."""

    prompt: str
    schema: dict[str, Any]
    values: dict[str, str]
    instructions: str | None = None


def non_retryable(exc: Exception) -> ApplicationError:
    return ApplicationError(str(exc), type=type(exc).__name__, non_retryable=True)


class Prompts:
    """
    `runner` holds the run's workspace, whose clones the prompts are read from.

    `base_root`: the version's combined `.fact/` (its folder) when it extends a base (`extends`): a prompt the home's
    clone lacks is its base's, read there on the runner, so a project file still replaces the base's. For fact's
    built-in workflows, the folder they were loaded from: their runs' prompts (`AgentStepInput.factory_prompts`) are read
    there alone.
    """

    def __init__(self, runner: Runner, reporter: StepReporter, base_root: Path | None = None) -> None:
        self._runner = runner
        self._reporter = reporter
        self._base_root = base_root

    async def handoff(self, spec: AgentStepInput, step: StepContext) -> str:
        """Return the handoff note of the task's last run for the task block; "" if there is none or it is unreadable."""
        if not spec.handoff_run_id:
            return ""
        note = await self._reporter.handoff_note(spec.handoff_run_id)
        found = "unavailable, left out" if note is None else "in the task block"
        step.log(f"handoff note of run {spec.handoff_run_id}: {found}")
        return note or ""

    async def prompt(self, spec: AgentStepInput, handoff: str = "") -> Rendered:
        """
        Return the rendered prompt, the output schema, the values it was made from and the instructions, if any.

        Both files come from the home's `.fact/prompts/`, or, for a built-in run, fact's own (`_read_prompt`).
        A new session's prompt starts with the task block (`first_prompt`); a resumed one already has it. `$sdk_api`
        and each `$shared_<name>` are filled only in a prompt that names them, and recorded as a note: the step's
        `prompt.md` holds the text. An interactive turn on a harness that takes instructions (`instructions_context`)
        gets the prompt rendered as a new session's, on every turn, as its instructions, and the person's message as
        its prompt.
        """
        try:
            schema_path = schema_file(spec.prompt_name)  # a resumed session still owes the original answer
            if spec.instructions_context is not None:  # both read side by side: a person may wait on the turn
                schema_text, (instructions, values) = await asyncio.gather(
                    self._read_prompt(spec, schema_path), self._first(spec, spec.instructions_context, handoff)
                )
            else:
                schema_text = await self._read_prompt(spec, schema_path)
            schema = merge_schema(schema_text, schema_path)
            if spec.output_schema is not None:
                schema = extend_schema(schema, spec.output_schema, f"the {spec.stage_id} step's output schema")
            if spec.instructions_context is not None:
                resumed = spec.resume_session_id and not spec.message  # woken by fact: why, in the resume prompt
                prompt = render_resume(spec.context) if resumed else spec.context
                return Rendered(prompt, schema, {**values, "message": spec.context}, instructions)
            if spec.resume_session_id:
                prompt = spec.context if spec.message else render_resume(spec.context)
                return Rendered(prompt, schema, {"context": spec.context})
            prompt, values = await self._first(spec, spec.context, handoff)
        except PromptError as exc:
            raise non_retryable(exc) from exc
        return Rendered(prompt, schema, values)

    async def _first(self, spec: AgentStepInput, context: str, handoff: str) -> tuple[str, dict[str, str]]:
        """Render a new session's prompt from `context`: the task block, the template, its shared texts; and its values."""
        template = await self._template(spec)
        values = variables(context, spec.handle.root, spec.stage_id)
        texts = await self._shared(spec, template)
        notes = {name: f"({shared_path(name)}, {len(text)} characters, in the prompt)" for name, text in texts.items()}
        if SDK_API in Template(template).get_identifiers():
            texts[SDK_API] = sdk_api_text()
            notes[SDK_API] = f"(fact's SDK API snapshot, {len(texts[SDK_API])} characters, in the prompt)"
        return first_prompt(template, {**values, **texts}, spec.task, handoff), values | notes

    async def _template(self, spec: AgentStepInput) -> str:
        template = await self._read_prompt(spec, prompt_file(spec.prompt_name))
        if template is None:
            msg = f"prompt {spec.prompt_name!r} not found at {prompt_file(spec.prompt_name)} in {self._where(spec)}"
            raise PromptError(msg)
        return template

    def _where(self, spec: AgentStepInput) -> object:
        return self._base_root if spec.factory_prompts else spec.home_repo or next(iter(spec.handle.repos), None)

    async def _shared(self, spec: AgentStepInput, template: str) -> dict[str, str]:
        """Read the shared text of each `$shared_<name>` the prompt names, from where the prompt itself is read."""
        names = list(shared_placeholders(template))
        read = await asyncio.gather(*(self._read_prompt(spec, shared_path(name)) for name in names))  # side by side
        texts: dict[str, str] = {}
        for name, text in zip(names, read, strict=True):
            if text is None:
                raise missing_shared(name, self._where(spec))
            texts[name] = text.strip()
        return texts

    async def _read_prompt(self, spec: AgentStepInput, relative: str) -> str | None:
        """Read a prompt file: fact's own for a built-in run, else the home repository's in the workspace."""
        if spec.factory_prompts:
            return None if self._base_root is None else await read_local(self._base_root, relative)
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
