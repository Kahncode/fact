"""
`fact-harness pi`: `pi --mode json`, the prompt on stdin, by the harness protocol.

It runs in the run's sandbox, in the workspace root, and starts `pi` in the request's working directory (the clone of
a workspace's one repository, whose `AGENTS.md` and skills Pi then loads itself; `--approve`, without which Pi skips a
project's skills when it does not run interactively), else in the root. Every extension is off but fact's own (`-ne
-e`), which gives the session its `submit_answer` tool (`fact.harness.pi.extension`). The session's folder is under the
workspace root, outside every clone (`fact.harness.pi.sessions`), given as `--session-dir`; a new session takes an id the harness picks (`--session-id`),
a resumed one is opened by its file (`--session`). The provider's key comes from the harness's environment (the
pool's secrets the step's harness value names): Pi reads `OPENROUTER_API_KEY`, `OPENAI_API_KEY` and the like itself.
A request's `instructions` are appended to Pi's system prompt on every turn (`--append-system-prompt` with the file
`fact.harness.protocol_io.instructions_file` wrote, which Pi reads), and an interactive turn that starts the session or
whose message starts with `/` reports Pi's commands (`fact.harness.pi.commands`): `/<skill> args` runs a skill, turned
into Pi's `/skill:<skill> args`.

Every line of Pi's stream is printed on stdout as it comes (the raw transcript), translated into fact's events and
read into the result. A session that ends without calling `submit_answer` gets one corrective turn, the same session
resumed with a prompt asking for the answer, then ends `no_answer`. Pi has no turn limit of its own: the harness counts
`turn_end` and stops Pi at the request's `max_turns`. Its version is what `pi --version` says; the models that
served the session are those its assistant messages say answered.
"""

import os
import shutil
import sys
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from fact.core.harness_commands import CommandsEvent, command_name
from fact.core.harness_protocol import (
    EVENTS_ENV,
    REQUEST_ENV,
    RESULT_ENV,
    HarnessRequest,
    HarnessResult,
    MessageEvent,
    ProgressEvent,
    SessionEnd,
)
from fact.harness.pi import extension, sessions
from fact.harness.pi.commands import list_argv, list_commands
from fact.harness.pi.stream import Stream, error_end, limit_resets_at, parse_line
from fact.harness.process import Child, UnsafeBatchArgumentError, check_batch_args, cli_version
from fact.harness.protocol_io import Events, agent_folder, instructions_file

NOT_INHERITED = frozenset({REQUEST_ENV, EVENTS_ENV, RESULT_ENV})  # the protocol's variables are the harness's alone
CORRECTIVE_PROMPT = (
    f"You ended the session without calling `{extension.SUBMIT_TOOL}`, so it has no answer. Call "
    f"`{extension.SUBMIT_TOOL}` now with your final answer, as the task asked; if the work is not finished, answer "
    "with what stopped you."
)


class HarnessError(RuntimeError):
    """The session cannot start (no `pi`, an argument a `.cmd` cannot take, a bad session id): the result says `error`."""


@dataclass
class Session:
    """Where one session lives and how far it went: its folder, its file once Pi wrote it, the processes it took."""

    session_id: str
    folder: Path
    cwd: Path  # where `pi` runs
    in_clone: bool = False  # `cwd` is a repository's clone, not the workspace root: its skills are approved
    max_turns: int | None = None  # Pi is stopped once the session took this many turns without an answer
    resume: Path | None = None  # the file `--session` opens; None for a new session
    instructions: Path | None = None  # the file of the request's instructions, appended to Pi's system prompt
    stream: Stream = field(default_factory=Stream)
    exit_code: int = 0
    stderr: str = ""
    turn_limit_reached: bool = False
    corrected: bool = False

    @property
    def extension(self) -> Path:
        return self.folder / extension.EXTENSION_FILE


def _binary() -> list[str]:
    binary = shutil.which("pi")  # finds pi.cmd on Windows through PATHEXT
    if binary is None:
        msg = "pi not found on PATH; install Pi: npm install --global @earendil-works/pi-coding-agent"
        raise HarnessError(msg)
    return [binary]


def build_argv(request: HarnessRequest, session: Session, command: Sequence[str] | None = None) -> list[str]:
    """Return the `pi` command line; `command` replaces the `pi` binary (tests use a fake). Never the prompt."""
    argv = [*(command or _binary()), "--mode", "json", "-ne", "-e", str(session.extension)]
    argv += ["--session-dir", str(session.folder)]
    if request.model:
        argv += ["--model", request.model]
    if request.tools:  # only these tools exist, and the answer's
        argv += ["--tools", ",".join([*request.tools, extension.SUBMIT_TOOL])]
    if session.in_clone:  # the repository's own skills, which Pi skips in json mode without it
        argv.append("--approve")
    if session.instructions is not None:  # Pi reads the file a path names
        argv += ["--append-system-prompt", str(session.instructions)]
    argv += request.arguments
    argv += ["--session", str(session.resume)] if session.resume else ["--session-id", session.session_id]
    try:
        check_batch_args(argv)
    except UnsafeBatchArgumentError as exc:
        raise HarnessError(str(exc)) from exc
    return argv


def build_env(inherited: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return the `pi` command's environment: the harness's own, without the protocol's variables."""
    source = os.environ if inherited is None else inherited
    return {k: v for k, v in source.items() if k.upper() not in NOT_INHERITED}


def open_session(request: HarnessRequest, root: Path) -> Session:
    """
    Return the session to run, its folder under the workspace `root`: the request's to resume, else a new one.

    `pi` runs in the request's working directory under `root`, a resumed session's file pointed at it.
    """
    session_id = request.resume_session_id or str(uuid.uuid4())
    try:
        folder = sessions.folder(root, session_id)
        cwd = agent_folder(root, request)
    except ValueError as exc:
        raise HarnessError(str(exc)) from exc
    session = Session(session_id=session_id, folder=folder, cwd=cwd, max_turns=request.max_turns, in_clone=cwd != root)
    if request.resume_session_id:
        file = sessions.session_file(folder, session_id)
        if file is None:
            msg = f"Pi session {session_id} is not in {folder}: nothing to resume"
            raise HarnessError(msg)
        sessions.point_at(file, cwd)
        session.resume = file
    folder.mkdir(parents=True, exist_ok=True)
    session.extension.write_text(extension.render(request.answer_schema), encoding="utf-8")
    return session


def _write_raw(line: str) -> None:
    sys.stdout.buffer.write(line.encode("utf-8") + b"\n")
    sys.stdout.buffer.flush()  # the runner keeps it live as the raw transcript


async def _run_pi(argv: list[str], prompt: str, session: Session, events: Events) -> None:
    """Run one Pi process of the session to its exit; stop it at the turn limit."""
    child = await Child.start(argv, session.cwd, build_env(), prompt.encode("utf-8"))
    try:
        async for line in child.stdout():
            _write_raw(line)
            if (event := parse_line(line)) is None:
                continue
            for out in session.stream.events(event):
                events.write(out)
            stream = session.stream
            limit = session.max_turns
            if limit is not None and stream.answer is None and stream.turns >= limit:
                session.turn_limit_reached = True
                child.kill()
                break
        session.exit_code = await child.wait()
    except BaseException:
        child.kill()
        raise
    session.stderr = child.stderr_tail


def _needs_correction(session: Session) -> bool:
    """Say whether the session ended on its own, without an error or an answer, and Pi saved it to resume."""
    stream = session.stream
    if session.corrected or session.turn_limit_reached or stream.answer is not None or session.exit_code != 0:
        return False
    return not stream.error and sessions.session_file(session.folder, session.session_id) is not None


async def run_pi(
    request: HarnessRequest, events: Events, command: Sequence[str] | None = None, root: Path | None = None
) -> HarnessResult:
    """
    Run one session to its end, with its one corrective turn, and return its result; canceling it kills `pi`.

    `root` is the workspace root (default: the current folder), `pi` runs in the request's working directory under it.
    """
    root = root or Path.cwd()
    try:
        session = open_session(request, root)
        if request.instructions is not None:
            session.instructions = instructions_file(root, request.instructions)
        argv = build_argv(request, session, command)
    except (HarnessError, OSError) as exc:
        return HarnessResult(end="error", final_message=str(exc))
    cwd = session.cwd
    version = await cli_version(list(command or _binary()), cwd, build_env())
    events.write(MessageEvent(role="user", text=request.prompt))
    prompt = request.prompt
    if request.instructions is not None and (not request.resume_session_id or command_name(prompt)):
        listing = list_argv(command or _binary(), request.arguments, in_clone=session.in_clone)
        if (listed := await list_commands(listing, cwd, build_env())) is not None:
            events.write(CommandsEvent(commands=listed.commands))
            prompt = listed.prompt(prompt)  # `/<skill>` as Pi runs it
    try:
        await _run_pi(argv, prompt, session, events)
        if _needs_correction(session):
            session.corrected = True
            session.resume = sessions.session_file(session.folder, session.session_id)
            events.write(ProgressEvent(text=f"the session ended without {extension.SUBMIT_TOOL}: one corrective turn"))
            events.write(MessageEvent(role="user", text=CORRECTIVE_PROMPT))
            argv = build_argv(request, session, command)
            await _run_pi(argv, CORRECTIVE_PROMPT, session, events)
    except OSError as exc:
        return HarnessResult(end="error", final_message=f"cannot start {argv[0]} in {cwd}: {exc}")
    return result_of(session, datetime.now(UTC)).model_copy(update={"harness_version": version})


def session_end(session: Session) -> tuple[SessionEnd, str]:
    """
    How the session ended and the text that says why: the answer, the turn limit, an error, else no answer.

    An error is the last model call's `errorMessage`, else Pi's stderr when it exited non-zero (a key it could not
    find stops it before the session starts).
    """
    stream = session.stream
    if stream.answer is not None:
        return "answered", stream.final_message
    if session.turn_limit_reached:
        return "no_answer", f"the session reached its turn limit ({stream.turns} turns) without an answer"
    if stream.error:
        return error_end(stream.error), stream.error
    if session.exit_code != 0:
        text = session.stderr.strip() or f"pi exited with code {session.exit_code}"
        return error_end(text), text
    if stream.stop_reason == "aborted":
        return "error", stream.final_message or "the model call was aborted"
    return "no_answer", stream.final_message


def result_of(session: Session, now: datetime) -> HarnessResult:
    """Return the protocol's result of a session; a usage limit's reset when its error text gives one."""
    stream = session.stream
    end, message = session_end(session)
    usage = stream.usage()
    models = stream.served.listed()
    session_id = stream.session_id or session.session_id
    return HarnessResult(
        end=end,
        answer=stream.answer,
        final_message=message,
        session_id=session_id,
        session_files=sessions.files_of(session.folder, session_id, session.extension),
        usage=usage,
        turn_limit_reached=session.turn_limit_reached,
        limit_resets_at=limit_resets_at(message, now) if end == "rate_limited" else None,
        served_model=models[0].model if models else None,
        served_models=models,
        detail=(
            f"stop reason {stream.stop_reason}, {stream.turns} turns, peak context {usage.peak_context_tokens} tokens,"
            f" exit code {session.exit_code}{', after a corrective turn' if session.corrected else ''}"
        ),
    )
