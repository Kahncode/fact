"""
The step protocol's files, wherever the runner keeps them (`docs/guides/script-steps.md`, Step protocol).

Each `Script` step attempt gets its own folder of the workspace, `<root>/.fact-steps/<stage>-<attempt>/`, outside every
clone so nothing of it is committed: `input.json` (`FACT_INPUT`), `context.json` (`FACT_CONTEXT`), `result.json`
(`FACT_RESULT`) and `events.jsonl` (`FACT_EVENTS`). On `local` it is a folder of this machine; on `docker` it is in
the container, written and read through the runner like the clone's other files (`fact.worker.workspace_read`).
"""

import asyncio
import json
import math
import shutil
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from fact.core.step_inputs import StepNotice
from fact.core.step_protocol import (
    CONTEXT_ENV,
    EVENTS_ENV,
    INPUT_ENV,
    NOTIFY_EVENT,
    OUTPUT_EVENT,
    PROGRESS_EVENT,
    RESULT_ENV,
    USAGE_EVENT,
    ModelCall,
)
from fact.core.types import RunOutput, Usage, WorkspaceHandle
from fact.worker.runners.base import ExecExit, ExecLine, Runner, RunnerError
from fact.worker.runners.workspace_files import make_writable_and_retry
from pydantic import ValidationError

STEPS_DIR = ".fact-steps"
INPUT_FILE = "input.json"
CONTEXT_FILE = "context.json"
RESULT_FILE = "result.json"
EVENTS_FILE = "events.jsonl"
WRITE_TIMEOUT_S = 60.0
# `$0` is the step's folder: made afresh (a retry never reads an earlier attempt's result), the input from stdin into
# the file `$1`, an empty events file `$2`
_FRESH = 'rm -rf "$0" && mkdir -p "$0" && cat > "$0/$1" && : > "$0/$2"'
_WRITE = 'cat > "$0"'  # stdin into the file `$0`


def local(runner: Runner) -> bool:
    """Say whether the runner's paths are this machine's (`local`), rather than a container's."""
    return runner.capabilities().isolation == "none"


def step_folder(runner: Runner, handle: WorkspaceHandle, stage_id: str, attempt: int, base: str = STEPS_DIR) -> str:
    """Return the attempt's folder under `base` of the root, in the runner's terms (a container path on `docker`)."""
    return root_path(runner, handle, base, f"{stage_id}-{attempt}")


def root_path(runner: Runner, handle: WorkspaceHandle, *parts: str) -> str:
    """Return a path under the workspace root, in the runner's terms (resolved on `local`, posix on `docker`)."""
    if local(runner):
        return str(Path(handle.root).resolve().joinpath(*parts))
    return str(PurePosixPath(handle.root, *parts))


def protocol_env(runner: Runner, folder: str) -> dict[str, str]:
    """Return the protocol's variables: the paths of the attempt's four files."""
    join = (lambda name: str(Path(folder) / name)) if local(runner) else (lambda name: str(PurePosixPath(folder, name)))
    return {
        INPUT_ENV: join(INPUT_FILE),
        CONTEXT_ENV: join(CONTEXT_FILE),
        RESULT_ENV: join(RESULT_FILE),
        EVENTS_ENV: join(EVENTS_FILE),
    }


async def prepare_folder(  # noqa: PLR0913 - the file names are keyword-only
    runner: Runner,
    handle: WorkspaceHandle,
    folder: str,
    input_json: str,
    *,
    input_file: str = INPUT_FILE,
    events_file: str = EVENTS_FILE,
) -> None:
    """Make the attempt's folder afresh, holding its input and an empty events file; `RunnerError` if it cannot."""
    if local(runner):
        await asyncio.to_thread(_fresh_local, Path(folder), input_json, input_file, events_file)
        return
    await _sh(runner, handle, [runner.fact_sh, "-c", _FRESH, folder, input_file, events_file], input_json, folder)


async def write_file(runner: Runner, handle: WorkspaceHandle, folder: str, name: str, text: str) -> None:
    """Write `text` to the file `name` of a prepared attempt folder; `RunnerError` if it cannot."""
    if local(runner):
        await asyncio.to_thread(_write_local, Path(folder) / name, text)
        return
    path = str(PurePosixPath(folder, name))
    await _sh(runner, handle, [runner.fact_sh, "-c", _WRITE, path], text, path)


async def _sh(runner: Runner, handle: WorkspaceHandle, argv: list[str], stdin: str, target: str) -> None:
    code, out = -1, []
    stream = runner.exec(handle, argv, timeout=WRITE_TIMEOUT_S, stdin=stdin.encode())
    async for item in stream:
        if isinstance(item, ExecLine):
            out.append(item.text)
        elif isinstance(item, ExecExit):
            code = item.exit_code
    if code != 0:
        msg = f"cannot write {target} ({code}): {' '.join(out)[-500:]}"
        raise RunnerError(msg)


def _write_local(path: Path, text: str) -> None:
    try:
        path.write_text(text, encoding="utf-8")
    except OSError as exc:
        msg = f"cannot write {path}: {exc}"
        raise RunnerError(msg) from exc


def _fresh_local(folder: Path, input_json: str, input_file: str, events_file: str) -> None:
    try:
        if folder.exists():
            shutil.rmtree(folder, onexc=make_writable_and_retry)
        folder.mkdir(parents=True)
        (folder / input_file).write_text(input_json, encoding="utf-8")
        (folder / events_file).write_text("", encoding="utf-8")
    except OSError as exc:
        msg = f"cannot write {folder}: {exc}"
        raise RunnerError(msg) from exc


@dataclass
class Events:
    """What a script recorded in `FACT_EVENTS`; `errors` are the lines that are not protocol events."""

    outputs: list[RunOutput] = field(default_factory=list)
    notices: list[StepNotice] = field(default_factory=list)
    progress: list[str] = field(default_factory=list)
    calls: list[ModelCall] = field(default_factory=list)  # the models it called, in order
    errors: list[str] = field(default_factory=list)

    def usage(self) -> Usage:
        """Return its model calls added up; the cost is unknown (None) once one call has none, or without a call."""
        costs = [call.cost_usd for call in self.calls if call.cost_usd is not None]
        return Usage(
            tokens_in=sum(call.tokens_in for call in self.calls),
            tokens_out=sum(call.tokens_out for call in self.calls),
            cache_read_tokens=sum(call.cache_read_tokens for call in self.calls),
            cache_write_tokens=sum(call.cache_write_tokens for call in self.calls),
            cost_usd=math.fsum(costs) if costs and len(costs) == len(self.calls) else None,
        )

    def main_model(self) -> str | None:
        """Return the model of the most calls, the latest on a tie, as a harness's; None when it reported none."""
        counts = Counter(call.model for call in reversed(self.calls))  # the first counted wins a tie
        return counts.most_common(1)[0][0] if counts else None


def parse_events(text: str) -> Events:
    """
    Parse the events file: one JSON object per line, each with one of `output`, `notify`, `progress` or `usage`.

    An `output` is a run output (`RunOutput`; its `key` defaults to its `output_type`), a `notify` a notification
    (`StepNotice`: `title`, `body`, `link`, `severity`, `icon`, `chat`), a `progress` a line of text, a `usage` what one
    model call used (`ModelCall`). Blank lines are skipped.
    """
    events = Events()
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            _add(events, json.loads(line))
        except (ValueError, ValidationError, TypeError) as exc:
            events.errors.append(f"{EVENTS_ENV} line {number}: {exc}")
    return events


def _add(events: Events, event: Any) -> None:  # noqa: ANN401 - any JSON value, checked here
    if not isinstance(event, dict) or len(event) != 1:
        msg = "an event is an object with one key: output, notify, progress or usage"
        raise TypeError(msg)
    ((event_name, value),) = event.items()
    if event_name == OUTPUT_EVENT:
        if not isinstance(value, dict):
            msg = "an output is an object"
            raise TypeError(msg)
        events.outputs.append(RunOutput.model_validate({"key": value.get("output_type"), **value}))
    elif event_name == NOTIFY_EVENT:
        events.notices.append(StepNotice.model_validate(value))
    elif event_name == PROGRESS_EVENT:
        events.progress.append(str(value))
    elif event_name == USAGE_EVENT:
        events.calls.append(ModelCall.model_validate(value))
    else:
        msg = f"unknown event {event_name!r}: output, notify, progress or usage"
        raise TypeError(msg)
