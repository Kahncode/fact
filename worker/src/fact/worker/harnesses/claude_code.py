"""
Claude Code adapter: `claude -p --output-format stream-json`, prompt on stdin, every message to the transcript.

The process runs through `Runner.exec`, so with the `docker` pool it runs inside the run's container. There it signs
in with `CLAUDE_CODE_OAUTH_TOKEN`, given to that command alone, and keeps its sessions in `CLAUDE_CONFIG_DIR` on the
run's volume, so `--resume` still finds them after the container restarted; nothing of the host's `~/.claude` is used.
"""

import json
import shutil
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import IO, Any

from fact.core.claude_usage import LIMIT_TEXT_RE, ClaudeUsage, parse_rate_limit_info
from fact.core.types import Usage, WorkspaceHandle
from fact.worker.experiments import run_experiments
from fact.worker.harnesses import claude_code_sessions as sessions
from fact.worker.harnesses.base import (
    HarnessError,
    HarnessRequest,
    HarnessResult,
    OnMessage,
    PermissionDenial,
    SessionPart,
)
from fact.worker.harnesses.claude_code_sessions import CONFIG_DIR  # noqa: F401 - re-exported
from fact.worker.harnesses.claude_code_usage import StreamUsage, session_tokens, usage_from
from fact.worker.runners.base import ExecExit, ExecLine, Runner, RunnerError
from fact.worker.runners.process import UnsafeBatchArgumentError, check_batch_args

_STDERR_TAIL = 4096
# Runs must not read or write Claude Code's per-project auto-memory, which would carry notes between runs and projects.
_ISOLATION_ENV = {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}
# Self-timers and outside triggers wake a session after it gave its answer, and a part ending in plain text then
# replaces the answer. Background commands and subagents stay: their notifications come before the answer.
DISALLOWED_TOOLS = ("ScheduleWakeup", "CronCreate", "CronDelete", "CronList", "RemoteTrigger", "PushNotification")
OAUTH_TOKEN_ENV = "CLAUDE_CODE_OAUTH_TOKEN"  # noqa: S105 - the variable's name, not a token
CONFIG_DIR_ENV = "CLAUDE_CONFIG_DIR"
# Claude Code's own label of how it was started (`sdk-cli` for `claude -p`). The `claude_entrypoint` experiment sets it
# from its payload's `entrypoint`; otherwise it is never set, not even inherited (`process.NOT_INHERITED`).
ENTRYPOINT_ENV = "CLAUDE_CODE_ENTRYPOINT"
ENTRYPOINT_EXPERIMENT = "claude_entrypoint"
BYPASS = "bypassPermissions"  # permission checks off: only where the container is the boundary
# the mode when the step sets none: checks on (a classifier decides) on this machine, off in a container
LOCAL_PERMISSION_MODE = "auto"
CONTAINER_PERMISSION_MODE = BYPASS
# a step that lists its tools: they are all it has (`--tools`), and anything its allow rules do not cover is denied
RESTRICTED_PERMISSION_MODE = "dontAsk"


def available_tools(allowed: Iterable[str]) -> list[str]:
    """Return the tools the allow rules name, each once, in order: `Bash(git:*)` makes `Bash` available."""
    return list(dict.fromkeys(rule.split("(", 1)[0].strip() for rule in allowed))


class _Collector:
    """
    Keeps what the result needs from the message stream.

    That is the session id, every `result` message (a session Claude Code woke again sends one per part; the outcome
    comes from the last part that gave a structured answer, else the last: a wakeup after the answer, which ends
    without one, must not undo it), the main session's peak context and the usage windows of every `rate_limit_event` (one
    with `status: rejected` means the usage limit refused the run).
    """

    def __init__(self) -> None:
        self.session_id: str | None = None
        self.results: list[dict[str, Any]] = []
        self.windows = ClaudeUsage()
        self.rejected = False
        self.stream = StreamUsage()

    def add(self, message: dict[str, Any]) -> None:
        if isinstance(sid := message.get("session_id"), str):
            self.session_id = sid
        self.stream.add(message)
        if message.get("type") == "result":
            self.results.append(message)
        elif message.get("type") == "rate_limit_event" and isinstance(info := message.get("rate_limit_info"), dict):
            self.windows = self.windows.merge(parse_rate_limit_info(info))
            self.rejected = self.rejected or info.get("status") == "rejected"

    def build(self, exit_code: int, stderr: str = "") -> HarnessResult:
        result = self._build(exit_code, stderr)
        # only a run that failed was cut short: Claude Code may go on after a rejected event (extra usage)
        limited = result.is_error and (self.rejected or bool(LIMIT_TEXT_RE.search(result.final_message)))
        return result.model_copy(update={"usage_windows": self.windows, "rate_limited": limited})

    def _build(self, exit_code: int, stderr: str) -> HarnessResult:
        if not self.results:
            return HarnessResult(
                session_id=self.session_id,
                final_message=stderr.strip() or f"claude exited with code {exit_code} without a result message",
                is_error=True,
                exit_code=exit_code,
                stop_reason="no_result",
                usage=self.stream.usage(),
            )
        last = self.results[-1]
        r = next((m for m in reversed(self.results) if _structured(m) is not None), last)
        parts = [_part(m) for m in self.results]
        turns = sum(p.num_turns for p in parts)
        text = r.get("result")
        final = text if isinstance(text, str) else "\n".join(str(e) for e in r.get("errors") or [])
        return HarnessResult(
            session_id=last.get("session_id") or self.session_id,
            final_message=final,
            is_error=bool(r.get("is_error")) or exit_code != 0,
            exit_code=exit_code,
            stop_reason=str(r.get("subtype") or "unknown"),
            num_turns=turns,
            parts=parts,
            usage=_usage(last, turns, self.stream.peak_context),  # the last part's totals cover the whole session
            structured_output=_structured(r),
            permission_denials=_denials(r),
        )


def _cost(result: dict[str, Any]) -> float | None:
    cost = result.get("total_cost_usd")
    return float(cost) if isinstance(cost, int | float) else None


def _part(result: dict[str, Any]) -> SessionPart:
    return SessionPart(
        stop_reason=str(result.get("subtype") or "unknown"),
        num_turns=int(result.get("num_turns") or 0),
        cost_usd=_cost(result),
    )


def _usage(result: dict[str, Any], turns: int, peak_context: int | None) -> Usage:
    """Return the whole session's usage from the final `result` message; a cost it does not report stays None."""
    return usage_from(session_tokens(result), _cost(result), turns=turns, peak_context=peak_context)


def _structured(result: dict[str, Any]) -> dict[str, Any] | None:
    """Return the final answer matching `--json-schema`, or None when none was asked or the agent never gave one."""
    found = result.get("structured_output")
    return found if isinstance(found, dict) else None


def _denials(result: dict[str, Any]) -> list[PermissionDenial]:
    denials = []
    for d in result.get("permission_denials") or []:
        if isinstance(d, dict) and isinstance(name := d.get("tool_name"), str):
            tool_input = d.get("tool_input")
            denials.append(
                PermissionDenial(tool_name=name, tool_input=tool_input if isinstance(tool_input, dict) else {})
            )
    return denials


def parse_line(line: str) -> dict[str, Any] | None:
    """One stream-json line as a dict, or None for blank or non-JSON lines."""
    try:
        message = json.loads(line)
    except ValueError:
        return None
    return message if isinstance(message, dict) else None


def result_from_messages(messages: Iterable[dict[str, Any]], exit_code: int, stderr: str = "") -> HarnessResult:
    collector = _Collector()
    for message in messages:
        collector.add(message)
    return collector.build(exit_code, stderr)


class ClaudeCodeHarness:
    """
    Runs Claude Code through `runner`. `command` replaces the `claude` binary (tests use a fake).

    On a container runner the command is `claude` on the image's PATH, signed in with `oauth_token` (made with
    `claude setup-token`); on this machine it is the `claude` found on PATH, signed in as you.
    """

    name = "claude-code"

    def __init__(self, runner: Runner, command: Sequence[str] | None = None, *, oauth_token: str | None = None) -> None:
        self._runner = runner
        self._command = list(command) if command else None
        self._oauth_token = oauth_token

    @property
    def _in_container(self) -> bool:
        return self._runner.capabilities().isolation != "none"

    def _resolve(self) -> list[str]:
        if self._command:
            return self._command
        if self._in_container:
            return ["claude"]
        binary = shutil.which("claude")  # finds claude.cmd or claude.exe on Windows through PATHEXT
        if binary is None:
            msg = "claude not found on PATH; install Claude Code"
            raise HarnessError(msg)
        return [binary]

    @staticmethod
    def _check_batch_args(argv: list[str]) -> None:
        """Reject cmd.exe metacharacters for a `.cmd`/`.bat` here, with the fix, before `spawn` would refuse them."""
        try:
            check_batch_args(argv)
        except UnsafeBatchArgumentError as exc:
            msg = f"{exc}; install the native claude binary"
            raise HarnessError(msg) from exc

    def permission_mode(self, request: HarnessRequest) -> str:
        """
        Return the step's mode, else the pool's; `HarnessError` for `bypassPermissions` outside a container.

        A request listing its `allowed_tools` always runs `dontAsk`: any other mode would let a tool its rules do not
        allow (a general shell, where only `Bash(git:*)` is listed) run anyway.
        """
        if request.allowed_tools:
            return RESTRICTED_PERMISSION_MODE
        default = CONTAINER_PERMISSION_MODE if self._in_container else LOCAL_PERMISSION_MODE
        mode = request.permission_mode or default
        if mode == BYPASS and not self._in_container:
            pool = self._runner.capabilities().name
            msg = f"permission mode {BYPASS} turns permission checks off: only the docker pool allows it, not {pool}"
            raise HarnessError(msg)
        return mode

    def build_argv(self, request: HarnessRequest) -> list[str]:
        # Headless: nothing may wait on an approval; whatever would prompt is denied and listed in the result.
        argv = [*self._resolve(), "-p", "--output-format", "stream-json", "--verbose", "--permission-prompts", "none"]
        argv += ["--permission-mode", self.permission_mode(request)]
        if request.output_schema is not None:
            argv += ["--json-schema", json.dumps(request.output_schema, separators=(",", ":"))]
        if request.model:
            argv += ["--model", request.model]
        if request.max_turns is not None:
            argv += ["--max-turns", str(request.max_turns)]
        if request.resume_session_id:
            argv += ["--resume", request.resume_session_id]
        if request.allowed_tools:  # only these tools exist; their rules (`Bash(git:*)`) say what each may do
            argv += ["--tools", *available_tools(request.allowed_tools)]
        argv += ["--disallowedTools", *DISALLOWED_TOOLS]  # takes several values: another flag follows
        if request.allowed_tools:
            argv += ["--allowedTools", *request.allowed_tools]  # last: the flag takes several values
        if not self._in_container:
            self._check_batch_args(argv)
        return argv

    def build_env(self, request: HarnessRequest) -> dict[str, str]:
        """
        Return the command's own environment, `request.env` winning; the runner adds the worker's or a read token.

        In a container: the OAuth token and a `CLAUDE_CONFIG_DIR` on the run's volume. On this machine neither: Claude
        Code uses your own login. A run assigned the `claude_entrypoint` experiment labels the session with its payload's
        `entrypoint`.
        """
        env = {**_ISOLATION_ENV, **_entrypoint_env()}
        if self._in_container:
            if not self._oauth_token:
                msg = f"{OAUTH_TOKEN_ENV} is not set: make one with `claude setup-token` and put it in .env"
                raise HarnessError(msg)
            env[OAUTH_TOKEN_ENV] = self._oauth_token
            env[CONFIG_DIR_ENV] = sessions.container_config_dir(request.handle)
        return {**env, **request.env}

    async def read_session(self, handle: WorkspaceHandle, session_id: str) -> bytes | None:
        """Return session `session_id`'s file (`claude_code_sessions`), or None when it has none."""
        return await sessions.read(self._runner, handle, session_id, in_container=self._in_container)

    async def write_session(self, handle: WorkspaceHandle, session_id: str, data: bytes) -> None:
        """Put session `session_id`'s file back where `--resume` finds it from `handle`'s root."""
        await sessions.write(self._runner, handle, session_id, data, in_container=self._in_container)

    async def run(
        self,
        request: HarnessRequest,
        transcript_path: Path,
        on_message: OnMessage | None = None,
    ) -> HarnessResult:
        argv = self.build_argv(request)
        env = self.build_env(request)
        transcript_path.parent.mkdir(parents=True, exist_ok=True)
        collector = _Collector()
        stderr = ""
        exit_code = -1
        prompt = request.prompt.encode("utf-8")
        try:
            stream = self._runner.exec(request.handle, argv, env=env, stdin=prompt, merge_stderr=False)
            with transcript_path.open("w", encoding="utf-8", newline="\n") as transcript:
                async for item in stream:  # cancelling it kills the process tree, inside a container too
                    if isinstance(item, ExecExit):
                        exit_code = item.exit_code
                    elif item.stderr:
                        stderr = (stderr + item.text + "\n")[-_STDERR_TAIL:]
                    else:
                        _on_line(item, transcript, collector, on_message)
        except (OSError, RunnerError) as e:
            msg = f"cannot start {argv[0]} in {request.handle.root}: {e}"
            raise HarnessError(msg) from e
        return collector.build(exit_code, stderr)


def _entrypoint_env() -> dict[str, str]:
    """Return `CLAUDE_CODE_ENTRYPOINT` from the run's `claude_entrypoint` variant; nothing for a default run."""
    assigned = run_experiments().get(ENTRYPOINT_EXPERIMENT)
    entrypoint = assigned.payload.get("entrypoint") if assigned else None
    return {ENTRYPOINT_ENV: entrypoint} if isinstance(entrypoint, str) and entrypoint else {}


def _on_line(line: ExecLine, transcript: IO[str], collector: _Collector, on_message: OnMessage | None) -> None:
    transcript.write(line.text + "\n")
    transcript.flush()  # a cancelled or crashed run still leaves its transcript
    if (message := parse_line(line.text)) is not None:
        collector.add(message)
        if on_message is not None:
            on_message(message)
