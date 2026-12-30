"""
`fact-harness codex`: `codex exec --json`, the prompt on stdin, by the harness protocol.

It runs in the run's sandbox, in the workspace root, and starts `codex` in the request's working directory (the clone
of a workspace's one repository, whose `AGENTS.md` Codex then reads itself), else in the root, which is no git
repository (`--skip-git-repo-check`). Codex keeps its state in `CODEX_HOME` under the workspace root, outside every
clone (`fact.harness.codex.sessions`), so no session reads this machine's own Codex config or another run's. It signs in
with the machine's ChatGPT login, linked into that home (`fact.harness.codex.login`), else `CODEX_API_KEY` (given to this
command alone by the runner). A session whose login could not be refreshed, for a reason that passes, is tried again. The
answer comes through `--output-schema`, in the strict form Codex's model needs (`fact.harness.codex.schema`); a session
resumes with `codex exec resume <id>`. Nothing waits on an approval (`approval_policy="never"`): Codex's sandbox decides
what a command may do. Every `--json` line is printed on stdout as it comes (the raw transcript), translated into
fact's events, and read into the result. Codex reports tokens but no cost, so fact estimates it from a price table
(`fact.harness.codex.prices`), unknown for a model the table does not have. It has no turn limit, so `max_turns` is not
applied. Its version is what `codex --version` says, the model it ran on what the session's file records for its turns
(`turn_context`): its `--json` events name neither.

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
from dataclasses import dataclass
from pathlib import Path

from fact.core.harness_protocol import (
    EVENTS_ENV,
    REQUEST_ENV,
    RESULT_ENV,
    HarnessRequest,
    HarnessResult,
    MessageEvent,
    NoticeEvent,
    ProgressEvent,
)
from fact.core.harness_spec import LOGIN_ENV
from fact.harness.codex import sessions
from fact.harness.codex.errors import CredentialError, HarnessError
from fact.harness.codex.login import LoginRetries, link_login
from fact.harness.codex.result import login_failure, protocol_result
from fact.harness.codex.schema import strict_schema
from fact.harness.codex.stream import APPLY_PATCH, Collector, EventTranslator, parse_line
from fact.harness.codex.usage_windows import AUTH_FILE
from fact.harness.process import Child, UnsafeBatchArgumentError, check_batch_args, cli_version
from fact.harness.protocol_io import Events, agent_folder

API_KEY_ENV = "CODEX_API_KEY"  # what `codex exec` signs in with
HOME_ENV = "CODEX_HOME"
NOT_INHERITED = frozenset({HOME_ENV, REQUEST_ENV, EVENTS_ENV, RESULT_ENV, LOGIN_ENV})
READ_ONLY, WORKSPACE_WRITE, FULL_ACCESS = "read-only", "workspace-write", "danger-full-access"
SANDBOX_MODES = frozenset({READ_ONLY, WORKSPACE_WRITE, FULL_ACCESS})
WEB_SEARCH = "web_search"
GO_ON = "The connection was lost for a moment. Go on where you stopped, and give your final answer once done."
SCHEMA_FILE = "fact-answer-schema.json"  # in the Codex home: the strict answer schema `--output-schema` reads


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
    if request.writable_folders:  # read by the `workspace-write` mode alone
        argv += ["-c", f"sandbox_workspace_write.writable_roots={json.dumps(request.writable_folders)}"]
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
            f"Codex has no login and {API_KEY_ENV} is not set: `fact runner configure` signs it in with a ChatGPT plan or"
            " an API key (on GitHub runners, set the key in the repository's Actions secrets)"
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
        build_argv(request, command, schema_path)  # a request it refuses starts nothing
        login = link_login(home)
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
    translator = EventTranslator(earlier, home)
    tries = _Tries(command, schema_path, cwd, env, events, Collector(), translator, LoginRetries(login))
    try:
        code, stderr = await tries.run(request)
    except OSError as exc:
        return HarnessResult(end="error", final_message=f"cannot start codex in {cwd}: {exc}")
    result = protocol_result(tries.collector, request, home, code, stderr, earlier=earlier)
    return result.model_copy(update={"harness_version": version})


@dataclass(frozen=True)
class _Tries:
    """One session's runs of `codex`: one, and another each time its login could not be refreshed for now."""

    command: Sequence[str] | None
    schema_path: Path | None
    cwd: Path
    env: Mapping[str, str]
    events: Events
    collector: Collector
    translator: EventTranslator
    retries: LoginRetries

    async def run(self, request: HarnessRequest) -> tuple[int, str]:
        """Return the last run's exit code and stderr; `OSError` when `codex` cannot start."""
        attempt = request
        while True:
            self.retries.starting()
            argv = build_argv(attempt, self.command, self.schema_path)
            child = await Child.start(argv, self.cwd, self.env, attempt.prompt.encode("utf-8"))
            code = await self._follow(child)
            if not await self._again(code, child.stderr_tail):
                return code, child.stderr_tail
            self.collector.failure = None
            if self.collector.worked and self.collector.session_id is not None:  # its work is kept, not done twice
                go_on = {"prompt": GO_ON, "resume_session_id": self.collector.session_id}
                attempt = request.model_copy(update=go_on)

    async def _follow(self, child: Child) -> int:
        """Read `codex`'s output to its end, into the transcript, the events and the collector; return its exit code."""
        try:
            async for line in child.stdout():
                _write_raw(line)
                if (event := parse_line(line)) is not None:
                    self.collector.add(event)
                    for out in self.translator.events(event):
                        self.events.write(out)
            return await child.wait()
        except BaseException:
            child.kill()
            raise

    async def _again(self, code: int, stderr: str) -> bool:
        """Whether to run `codex` again: its login could not be refreshed, and what that needed was waited for."""
        failure = None if self.collector.turns_completed else login_failure(self.collector, code, stderr)
        if failure in {"unreachable", "replaced"}:
            self.events.write(ProgressEvent(text=f"Codex's login could not be refreshed ({failure}): waiting"))
        if not await self.retries.again(failure):
            return False
        text = "Codex's login could not be refreshed: trying the session again"
        self.events.write(NoticeEvent(notice_type="api_retry", severity="warning", text=text))
        return True
