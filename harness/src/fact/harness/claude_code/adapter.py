"""
`fact-harness claude-code`: `claude -p --output-format stream-json`, the prompt on stdin, by the harness protocol.

It runs in the run's sandbox, in the workspace root, and starts `claude` in the request's working directory (the clone
of a workspace's one repository, whose `AGENTS.md`, settings and skills Claude Code then loads itself), else in the
root: in the run's container on `docker`, where it signs in with `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY` or
another endpoint's `ANTHROPIC_AUTH_TOKEN` (given to this command alone by the runner, the ones not used empty) and keeps its sessions in `CLAUDE_CONFIG_DIR` under the workspace root, on the run's volume and outside
every clone; on the runner's own machine with your own login and config dir. Every stream-json line is printed on
stdout as it comes (the raw transcript), translated into fact's events, and read into the result; the partial messages
(`--include-partial-messages`, the text as it is written) become `text_delta` events and stay out of the raw transcript,
which gets each message whole.

A request with `keep_alive_s` (an interactive turn) goes to the session's live `claude` instead, started when there is
none (`fact.harness.claude_code.live`); its result, events and raw transcript are the same. Its instructions and answer
schema then go in Claude Code's `initialize` request, not on the command line. A request with `prepare` only starts
that `claude`, for the session's first turn to take (`live.prepare_live`).

A request's `instructions` go into the system prompt on every turn (`--append-system-prompt-file`, a file under the
workspace root named by its content: `fact.harness.protocol_io.instructions_file`), and its prompt is the person's
message. Such a turn lists its commands (`fact.harness.claude_code.commands`) when it starts the session or its message
starts with `/<name>`, reports them in a `commands` event (a live turn, from its `initialize` answer), and refuses a built-in that does not work in a chat (ended
`command`). A message starting with `/<name>` runs as a batch `claude -p`, the session's live `claude` stopped first
(it would answer the next turn from before the command); a turn that ran its command without the model ends
`command`. A session given
`FACT_HARNESS_STEERING` (a person's instructions while it runs) keeps `claude`'s stdin open in stream-json and sends
each instruction as a user message (`fact.harness.claude_code.steered`).
"""

import asyncio
import json
import os
import shutil
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from fact.core.harness_commands import CommandsEvent, command_name
from fact.core.harness_protocol import (
    EVENTS_ENV,
    REQUEST_ENV,
    RESULT_ENV,
    STEERING_ENV,
    HarnessRequest,
    HarnessResult,
    MessageEvent,
)
from fact.core.live_sessions import read_record, session_record
from fact.harness.claude_code import sessions
from fact.harness.claude_code.collector import Collector, parse_line, protocol_result
from fact.harness.claude_code.commands import list_argv, list_commands, refusal, reported
from fact.harness.claude_code.events import EventTranslator, is_partial
from fact.harness.claude_code.live import prepare_live, run_live_turn
from fact.harness.claude_code.live_process import forget
from fact.harness.claude_code.steered import SteeredSession
from fact.harness.process import Child, UnsafeBatchArgumentError, check_batch_args
from fact.harness.protocol_io import Events, agent_folder, instructions_file, steering_file

# Runs must not read or write Claude Code's per-project auto-memory, which would carry notes between runs and projects.
_ISOLATION_ENV = {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}
# Set by a Claude Code session the worker was started from (`CLAUDE_CODE_ENTRYPOINT=cli`): passed on, it would label
# every session, so a session reports Claude Code's own entrypoint; the protocol's variables are the harness's alone.
NOT_INHERITED = frozenset({"CLAUDE_CODE_ENTRYPOINT", REQUEST_ENV, EVENTS_ENV, RESULT_ENV, STEERING_ENV})
# Self-timers and outside triggers wake a session after it gave its answer, and a part ending in plain text then
# replaces the answer. Background commands and subagents stay: their notifications come before the answer.
DISALLOWED_TOOLS = ("ScheduleWakeup", "CronCreate", "CronDelete", "CronList", "RemoteTrigger", "PushNotification")
OAUTH_TOKEN_ENV = "CLAUDE_CODE_OAUTH_TOKEN"  # noqa: S105 - the variable's name, not a token
# what it signs in with; one the runner gives empty is left out, so none of the machine's own wins over the one given
SIGN_IN_ENV = (OAUTH_TOKEN_ENV, "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
CONFIG_DIR_ENV = "CLAUDE_CONFIG_DIR"
BYPASS = "bypassPermissions"  # permission checks off: only where the container is the boundary
# the mode when the step sets none: checks on (a classifier decides) on this machine, off in a container
LOCAL_PERMISSION_MODE = "auto"
CONTAINER_PERMISSION_MODE = BYPASS
# a step that lists its tools: they are all it has (`--tools`), and anything its allow rules do not cover is denied
RESTRICTED_PERMISSION_MODE = "dontAsk"


class HarnessError(RuntimeError):
    """The session cannot start (no `claude`, a refused mode): the result says `error`."""


class CredentialError(HarnessError):
    """The credential the session signs in with is missing: the result says `credential_error`."""


def available_tools(allowed: Iterable[str]) -> list[str]:
    """Return the tools the allow rules name, each once, in order: `Bash(git:*)` makes `Bash` available."""
    return list(dict.fromkeys(rule.split("(", 1)[0].strip() for rule in allowed))


def _in_container(request: HarnessRequest) -> bool:
    return request.isolation == "container"


def permission_mode(request: HarnessRequest) -> str:
    """
    Return the step's mode, else the sandbox's default; `HarnessError` for `bypassPermissions` outside a container.

    A request listing its `tools` always runs `dontAsk`: any other mode would let a tool its rules do not allow (a
    general shell, where only `Bash(git:*)` is listed) run anyway.
    """
    if request.tools:
        return RESTRICTED_PERMISSION_MODE
    default = CONTAINER_PERMISSION_MODE if _in_container(request) else LOCAL_PERMISSION_MODE
    mode = request.permission_mode or default
    if mode == BYPASS and not _in_container(request):
        msg = f"permission mode {BYPASS} turns permission checks off: only a container allows it"
        raise HarnessError(msg)
    return mode


def _binary() -> list[str]:
    binary = shutil.which("claude")  # finds claude.cmd or claude.exe on Windows through PATHEXT
    if binary is None:
        msg = "claude not found on PATH; install Claude Code"
        raise HarnessError(msg)
    return [binary]


def build_argv(
    request: HarnessRequest,
    command: Sequence[str] | None = None,
    instructions: Path | None = None,
    *,
    live: bool = False,
) -> list[str]:
    """
    Return the `claude` command line; `command` replaces the `claude` binary (tests use a fake). Never the prompt.

    `instructions` is the file of the request's instructions, appended to Claude Code's system prompt. A `live` one
    has no answer schema: it comes with the instructions in the first turn's `initialize` request.
    """
    # Headless: nothing may wait on an approval; whatever would prompt is denied and listed in the result.
    argv = [
        *(command or _binary()),
        "-p",
        "--output-format",
        "stream-json",
        "--include-partial-messages",  # the text as it is written: `text_delta` events
        "--verbose",
        "--permission-prompts",
        "none",
    ]
    argv += ["--permission-mode", permission_mode(request), *request.arguments]
    for folder in request.writable_folders:
        argv += ["--add-dir", folder]  # takes several values: another flag follows, `--disallowedTools` at least
    if request.answer_schema is not None and not live:
        argv += ["--json-schema", json.dumps(request.answer_schema, separators=(",", ":"))]
    if request.model:
        argv += ["--model", request.model]
    if request.max_turns is not None:
        argv += ["--max-turns", str(request.max_turns)]
    if request.resume_session_id:
        argv += ["--resume", request.resume_session_id]
    if instructions is not None:
        argv += ["--append-system-prompt-file", str(instructions)]
    if request.tools:  # only these tools exist; their rules (`Bash(git:*)`) say what each may do
        argv += ["--tools", *available_tools(request.tools)]
    argv += ["--disallowedTools", *DISALLOWED_TOOLS]  # takes several values: another flag follows
    if request.tools:
        argv += ["--allowedTools", *request.tools]  # last: the flag takes several values
    try:
        check_batch_args(argv)
    except UnsafeBatchArgumentError as exc:
        msg = f"{exc}; install the native claude binary"
        raise HarnessError(msg) from exc
    return argv


def build_env(request: HarnessRequest, root: Path, inherited: Mapping[str, str] | None = None) -> dict[str, str]:
    """
    Return the `claude` command's environment: the harness's own, auto-memory off.

    In a container also the config dir on the run's volume, under the workspace root `root`, and a sign-in must be there (`CredentialError`);
    on this machine neither: Claude Code uses your own login.
    """
    source = os.environ if inherited is None else inherited
    env = {k: v for k, v in source.items() if k.upper() not in NOT_INHERITED and (v or k.upper() not in SIGN_IN_ENV)}
    env |= _ISOLATION_ENV
    if _in_container(request):
        if not any(env.get(name) for name in SIGN_IN_ENV):
            msg = (
                f"{OAUTH_TOKEN_ENV} is not set: make one with `claude setup-token` and put it in .env,"
                " or an Anthropic API key as ANTHROPIC_API_KEY"
            )
            raise CredentialError(msg)
        env[CONFIG_DIR_ENV] = str(sessions.config_dir(root, in_container=True))
    return env


def _write_raw(line: str) -> None:
    sys.stdout.buffer.write(line.encode("utf-8") + b"\n")
    sys.stdout.buffer.flush()  # the runner keeps it live as the raw transcript


def _launch(
    request: HarnessRequest, command: Sequence[str] | None, root: Path, *, live: bool
) -> tuple[Path, list[str], dict[str, str]] | HarnessResult:
    """Return where `claude` runs, its command line and environment; or the result saying why it cannot start."""
    if request.prepare and not live:
        return HarnessResult(end="error", final_message="only a live session (keep_alive_s) is prepared")
    try:
        cwd = agent_folder(root, request)
        batch = request.instructions is not None and not live
        instructions = instructions_file(root, request.instructions) if batch and request.instructions else None
        return cwd, build_argv(request, command, instructions, live=live), build_env(request, root)
    except CredentialError as exc:
        return HarnessResult(end="credential_error", final_message=str(exc))
    except (HarnessError, ValueError, OSError) as exc:
        return HarnessResult(end="error", final_message=str(exc))


async def run_claude_code(
    request: HarnessRequest, events: Events, command: Sequence[str] | None = None, root: Path | None = None
) -> HarnessResult:
    """
    Run one session to its end and return its result; canceling it kills `claude`.

    `root` is the workspace root (default: the current folder), `claude` runs in the request's working directory under
    it. With `keep_alive_s`, run the turn through the session's live `claude`, which stays for the next turn (canceling
    it ends that `claude` too).
    """
    root = root or Path.cwd()
    name = command_name(request.prompt) if request.instructions is not None else None
    live = bool(request.keep_alive_s) and name is None
    launch = _launch(request, command, root, live=live)
    if isinstance(launch, HarnessResult):
        return launch
    cwd, argv, env = launch
    if request.prepare:
        return await prepare_live(request, events, argv, env, root=root, cwd=cwd)
    config = sessions.config_dir(root, in_container=_in_container(request))
    events.write(MessageEvent(role="user", text=request.prompt))
    if request.instructions is not None and not live and (name is not None or not request.resume_session_id):
        listed = await list_commands(list_argv(command or _binary(), request.arguments), cwd, env)
        if listed is not None:
            events.write(CommandsEvent(commands=reported(listed)))
            if (why := refusal(request.prompt, listed)) is not None:
                return HarnessResult(end="command", final_message=why, session_id=request.resume_session_id)
    if live:
        return await run_live_turn(request, events, argv, env, root=root, cwd=cwd, config=config)
    if request.keep_alive_s and request.resume_session_id:  # its live `claude` would not know of the command
        found = read_record(session_record(root, request.resume_session_id))
        if found is not None:
            await asyncio.to_thread(forget, root, found)
    return await _run_batch(request, events, argv, env, cwd=cwd, config=config, command=name)


async def _run_batch(  # noqa: PLR0913 - the session's parts
    request: HarnessRequest,
    events: Events,
    argv: list[str],
    env: dict[str, str],
    *,
    cwd: Path,
    config: Path,
    command: str | None = None,
) -> HarnessResult:
    """
    Run a batch `claude -p` to its end: the prompt on stdin, its stdout read whole (with a person's instructions).

    `command` names the command the prompt starts with, in an interactive turn: run without the model, it ends `command`.
    """
    if request.resume_session_id:
        sessions.put_in_place(config, cwd, request.resume_session_id)
    if (inbox := steering_file()) is not None:
        try:
            steered = await SteeredSession(request, events, inbox, _write_raw).run(argv, env, cwd)
        except OSError as exc:
            return HarnessResult(end="error", final_message=f"cannot start {argv[0]} in {cwd}: {exc}")
        return protocol_result(steered, sessions.files_of(config, cwd, steered.session_id))
    collector = Collector(fresh=not request.resume_session_id)
    translator = EventTranslator(collector)
    try:
        child = await Child.start(argv, cwd, env, request.prompt.encode("utf-8"))
    except OSError as exc:
        return HarnessResult(end="error", final_message=f"cannot start {argv[0]} in {cwd}: {exc}")
    try:
        async for line in child.stdout():
            message = parse_line(line)
            if not is_partial(message):  # the deltas stay out of the raw transcript: the whole message follows
                _write_raw(line)
            if message is not None:
                collector.add(message)
                for event in translator.events(message):
                    events.write(event)
        code = await child.wait()
    except BaseException:
        child.kill()
        raise
    result = collector.build(code, child.stderr_tail)
    return protocol_result(result, sessions.files_of(config, cwd, result.session_id), command)
