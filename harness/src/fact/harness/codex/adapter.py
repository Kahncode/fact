"""
`fact-harness codex`: `codex exec --json`, the prompt on stdin, by the harness protocol.

It runs in the run's sandbox, in the workspace root, and starts `codex` in the request's working directory (the clone
of a workspace's one repository, whose `AGENTS.md` Codex then reads itself), else in the root, which is no git
repository (`--skip-git-repo-check`). Codex keeps its state in `CODEX_HOME` under the workspace root, outside every
clone (`fact.harness.codex.sessions`), so no session reads this machine's own Codex config or another run's, and signs in with its home's `auth.json`, else `CODEX_API_KEY` (given to this command alone by the runner). The
answer comes through `--output-schema`, in the strict form Codex's model needs (`fact.harness.codex.schema`); a session
resumes with `codex exec resume <id>`. Nothing waits on an approval (`approval_policy="never"`): Codex's sandbox decides
what a command may do. Every `--json` line is printed on stdout as it comes (the raw transcript), translated into
fact's events, and read into the result. Codex reports tokens but no cost, so the cost stays unknown, and has no turn
limit, so `max_turns` is not applied. Its version is what `codex --version` says, the model it ran on what the session's
file records for its turns (`turn_context`): its `--json` events name neither.

Its sandbox mode is the value's own when its arguments name one (`--sandbox <mode>`, `-c sandbox_mode=<mode>`), else
the step's permission mode when it is one of Codex's modes, else from its tools: a value listing them gets
`read-only`, or `workspace-write` when they include `apply_patch`, and web search only when they include `web_search`
(Codex always has its shell, confined by that sandbox). Without any, `danger-full-access` in a container, where the
container is the boundary, and `workspace-write` on the runner's own machine, which refuses `danger-full-access`.
"""

import json
import os
import shutil
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from fact.core.harness_protocol import (
    EVENTS_ENV,
    REQUEST_ENV,
    RESULT_ENV,
    HarnessRequest,
    HarnessResult,
    MessageEvent,
    SessionEnd,
)
from fact.core.types import Usage
from fact.harness.codex import sessions
from fact.harness.codex.schema import answer_from, strict_schema
from fact.harness.codex.stream import APPLY_PATCH, CREDENTIAL_RE, LIMIT_RE, Collector, EventTranslator, parse_line
from fact.harness.codex.usage_windows import AUTH_FILE, limit_reset, subscription_windows
from fact.harness.process import Child, UnsafeBatchArgumentError, check_batch_args, cli_version
from fact.harness.protocol_io import Events, agent_folder

API_KEY_ENV = "CODEX_API_KEY"  # what `codex exec` signs in with
HOME_ENV = "CODEX_HOME"
NOT_INHERITED = frozenset({HOME_ENV, REQUEST_ENV, EVENTS_ENV, RESULT_ENV})
READ_ONLY, WORKSPACE_WRITE, FULL_ACCESS = "read-only", "workspace-write", "danger-full-access"
SANDBOX_MODES = frozenset({READ_ONLY, WORKSPACE_WRITE, FULL_ACCESS})
WEB_SEARCH = "web_search"
SCHEMA_FILE = "fact-answer-schema.json"  # in the Codex home: the strict answer schema `--output-schema` reads


class HarnessError(RuntimeError):
    """The session cannot start (no `codex`, a refused sandbox): the result says `error`."""


class CredentialError(HarnessError):
    """Nothing to sign in with: the result says `credential_error`."""


def _option(arguments: Sequence[str], i: int) -> tuple[str, str | None, int]:
    """Return the argument at `i`, the value it carries (`--opt=value` or the next one) and how many it spans."""
    arg = arguments[i]
    if "=" in arg and arg.startswith("--"):
        name, value = arg.split("=", 1)
        return name, value, 1
    return arg, arguments[i + 1] if i + 1 < len(arguments) else None, 2


def split_sandbox(arguments: Sequence[str]) -> tuple[str | None, list[str]]:
    """
    Return the sandbox mode the arguments name and the arguments without `--sandbox`/`-s`.

    `codex exec resume` takes no `--sandbox`, so the mode is always passed as `-c sandbox_mode=...`, which both take.
    """
    mode, rest, i = None, [], 0
    while i < len(arguments):
        name, value, span = _option(arguments, i)
        if name in {"-s", "--sandbox"} and value is not None:
            mode, i = value, i + span
            continue
        if name in {"-c", "--config"} and value is not None and value.replace(" ", "").startswith("sandbox_mode="):
            mode = value.split("=", 1)[1].strip().strip("\"'")
        rest.append(arguments[i])
        i += 1
    return mode, rest


def _in_container(request: HarnessRequest) -> bool:
    return request.isolation == "container"


def sandbox_mode(request: HarnessRequest) -> str:
    """Return the session's sandbox mode (the module's docstring); `HarnessError` for full access outside a container."""
    named, _ = split_sandbox(request.arguments)
    if named is not None:
        mode = named
    elif request.permission_mode in SANDBOX_MODES:
        mode = request.permission_mode
    elif request.tools:
        mode = WORKSPACE_WRITE if APPLY_PATCH in request.tools else READ_ONLY
    else:
        mode = FULL_ACCESS if _in_container(request) else WORKSPACE_WRITE
    if mode not in SANDBOX_MODES:
        msg = f"unknown Codex sandbox mode {mode!r}: one of {', '.join(sorted(SANDBOX_MODES))}"
        raise HarnessError(msg)
    if mode == FULL_ACCESS and not _in_container(request):
        msg = f"sandbox mode {FULL_ACCESS} turns Codex's sandbox off: only a container allows it"
        raise HarnessError(msg)
    return mode


def _binary() -> list[str]:
    binary = shutil.which("codex")  # finds codex.cmd on Windows through PATHEXT
    if binary is None:
        msg = "codex not found on PATH; install Codex (`npm install --global @openai/codex`)"
        raise HarnessError(msg)
    return [binary]


def _toml(value: str) -> str:
    return json.dumps(value)  # a JSON string is a TOML basic string


def build_argv(
    request: HarnessRequest, command: Sequence[str] | None = None, schema_path: Path | None = None
) -> list[str]:
    """
    Return the `codex exec` command line, the prompt read from stdin (`-`); `command` replaces the binary (tests).

    `schema_path` is the file holding the strict answer schema, None when the request asks for no answer.
    """
    _, arguments = split_sandbox(request.arguments)
    argv = [*(command or _binary()), "exec"]
    if request.resume_session_id:
        argv.append("resume")
    argv += ["--json", "--skip-git-repo-check"]
    argv += ["-c", f"sandbox_mode={_toml(sandbox_mode(request))}", "-c", 'approval_policy="never"']
    if request.tools and WEB_SEARCH not in request.tools:
        argv += ["-c", 'web_search="disabled"']
    if schema_path is not None:
        argv += ["--output-schema", str(schema_path)]
    if request.model:
        argv += ["--model", request.model]
    argv += arguments
    if request.resume_session_id:
        argv.append(request.resume_session_id)
    argv.append("-")
    try:
        check_batch_args(argv)
    except UnsafeBatchArgumentError as exc:
        msg = f"{exc}; install the native codex binary"
        raise HarnessError(msg) from exc
    return argv


def build_env(home: Path, inherited: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return the `codex` command's environment: the harness's own, `CODEX_HOME` the workspace's; `CredentialError`."""
    source = os.environ if inherited is None else inherited
    env = {k: v for k, v in source.items() if k.upper() not in NOT_INHERITED}
    if not env.get(API_KEY_ENV):
        env.pop(API_KEY_ENV, None)  # given empty: a login signs in, never a key of the machine's own
    if not env.get(API_KEY_ENV) and not (home / AUTH_FILE).is_file():
        msg = (
            f"{API_KEY_ENV} is not set: make an OpenAI API key and put it in .env (or the repository's Actions secrets)"
        )
        raise CredentialError(msg)
    env[HOME_ENV] = str(home)
    return env


def _write_raw(line: str) -> None:
    sys.stdout.buffer.write(line.encode("utf-8") + b"\n")
    sys.stdout.buffer.flush()  # the runner keeps it live as the raw transcript


async def run_codex(
    request: HarnessRequest, events: Events, command: Sequence[str] | None = None, root: Path | None = None
) -> HarnessResult:
    """
    Run one session to its end and return its result; canceling it kills `codex`.

    `root` is the workspace root (default: the current folder), `codex` runs in the request's working directory under it.
    """
    root = root or Path.cwd()
    home = sessions.codex_home(root)
    schema_path = home / SCHEMA_FILE if request.answer_schema is not None else None
    try:
        cwd = agent_folder(root, request)
        argv = build_argv(request, command, schema_path)
        env = build_env(home)
    except CredentialError as exc:
        return HarnessResult(end="credential_error", final_message=str(exc))
    except (HarnessError, ValueError) as exc:
        return HarnessResult(end="error", final_message=str(exc))
    home.mkdir(parents=True, exist_ok=True)  # Codex refuses a home that does not exist
    version = await cli_version(list(command or _binary()), cwd, env)
    if schema_path is not None and request.answer_schema is not None:
        schema_path.write_text(json.dumps(strict_schema(request.answer_schema)), encoding="utf-8")
    earlier = (
        sessions.earlier_of(sessions.session_file(home, request.resume_session_id))
        if request.resume_session_id
        else None
    )
    events.write(MessageEvent(role="user", text=request.prompt))
    collector = Collector()
    translator = EventTranslator(earlier)
    try:
        child = await Child.start(argv, cwd, env, request.prompt.encode("utf-8"))
    except OSError as exc:
        return HarnessResult(end="error", final_message=f"cannot start {argv[0]} in {cwd}: {exc}")
    try:
        async for line in child.stdout():
            _write_raw(line)
            if (event := parse_line(line)) is not None:
                collector.add(event)
                for out in translator.events(event):
                    events.write(out)
        code = await child.wait()
    except BaseException:
        child.kill()
        raise
    result = protocol_result(collector, request, home, code, child.stderr_tail, earlier=earlier)
    return result.model_copy(update={"harness_version": version})


def session_end(collector: Collector, answer: dict | None, exit_code: int, stderr: str) -> SessionEnd:
    """How the session ended, from the fixed set: its answer, else what stopped it, its key or a limit first."""
    if collector.turns_completed and answer is not None:
        return "answered"
    stopped = collector.failure or (stderr if exit_code != 0 or not collector.turns_completed else "")
    if CREDENTIAL_RE.search(stopped):
        return "credential_error"
    if LIMIT_RE.search(stopped):
        return "rate_limited"
    if collector.turns_completed and exit_code == 0:
        return "no_answer"
    return "error"


def protocol_result(  # noqa: PLR0913 - a resume's earlier usage is keyword-only
    collector: Collector,
    request: HarnessRequest,
    home: Path,
    exit_code: int,
    stderr: str = "",
    *,
    earlier: sessions.Earlier | None = None,
) -> HarnessResult:
    """
    Return the protocol's result: usage from the last completed turn, turns and peak context from the session file.

    `earlier` is what a resumed session's file held before this invocation: only what came after it counts.
    """
    session_id = collector.session_id
    path = sessions.session_file(home, session_id) if session_id else None
    recorded = sessions.rollout_usage(path, earlier)
    if collector.usage is not None:
        usage = sessions.tokens(sessions.since(collector.usage, earlier))
    elif recorded is not None and recorded.turns:
        usage = recorded.model_copy(update={"partial": True})  # cut short: what its calls recorded
    else:
        usage = Usage()
    if recorded is not None:
        usage = usage.model_copy(update={"turns": recorded.turns, "peak_context_tokens": recorded.peak_context_tokens})
    elif collector.turns_completed:
        usage = usage.model_copy(update={"turns": collector.turns_completed})
    answer = (
        answer_from(collector.last_message, request.answer_schema)
        if collector.last_message is not None and request.answer_schema is not None
        else None
    )
    end = session_end(collector, answer, exit_code, stderr)
    windows = subscription_windows(home, path, earlier)
    final = collector.last_message if end in {"answered", "no_answer"} else None
    if end == "answered":  # with `--output-schema` the last message is the answer: the text before it is the reply
        final = collector.previous_message or final
    final = final or collector.failure or stderr.strip() or f"codex exited with code {exit_code} without an answer"
    return HarnessResult(
        end=end,
        answer=answer if end == "answered" else None,
        final_message=final,
        session_id=session_id,
        session_files=[str(path)] if path is not None else [],
        usage=usage,
        limit_resets_at=limit_reset(windows) if end == "rate_limited" else None,
        usage_windows=windows,
        denied_tools=collector.denials,
        served_model=sessions.rollout_model(path, earlier),
        detail=(
            f"{collector.turns_completed} turn(s) completed, {usage.turns or 0} model calls,"
            f" peak context {usage.peak_context_tokens} tokens, exit code {exit_code}"
        ),
    )
