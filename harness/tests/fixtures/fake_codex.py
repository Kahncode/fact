"""
Stands in for `codex` in tests: records argv, stdin and environment, replays a `--json` fixture, then exits.

Driven by environment variables: FAKE_STREAM (fixture to replay), FAKE_RECORD (file for argv, prompt and env),
FAKE_EXIT (exit code), FAKE_STDERR (text for stderr), FAKE_HANG (sleep forever after the first line), FAKE_VERSION
(what `--version` prints, nothing when empty), FAKE_MODEL (the model its turns record, none when empty),
FAKE_ROLLOUT (recorded `token_count` records its session file gets after its own calls'), FAKE_CALLS (a file getting one
line per run: its argv, prompt and login).

When its home's `auth.json` holds `fails`, the turn fails with that message, after a first command when it also holds
`works`: what Codex does when it cannot refresh its login.

It keeps its sessions in CODEX_HOME as Codex does, refusing a home that does not exist: the thread it replays is saved
as `sessions/2026/12/04/rollout-<time>-<id>.jsonl`, its turn as a `turn_context` record naming its model and its model
calls as `token_count` records (two calls and a repeated count), and `exec resume <id>` fails as Codex does when that
session is not in the home. A resume appends to that file, its totals (and `turn.completed`'s usage) counting on from
the earlier invocations', as Codex's do.
"""

import json
import os
import sys
import time
from pathlib import Path

CALLS = (  # each model call's own counts, and the session's totals after it
    (
        {"input_tokens": 10000, "cached_input_tokens": 9800, "output_tokens": 50},
        {"input_tokens": 10000, "cached_input_tokens": 9800, "output_tokens": 50},
    ),
    (
        {"input_tokens": 14763, "cached_input_tokens": 14648, "output_tokens": 72},
        {"input_tokens": 24763, "cached_input_tokens": 24448, "output_tokens": 122},
    ),
)


def _home() -> Path:
    home = Path(os.environ["CODEX_HOME"])
    if not home.is_dir():
        sys.stderr.write(f'Error finding codex home: CODEX_HOME points to "{home}", but that path does not exist\n')
        raise SystemExit(1)
    return home


def _rollout(home: Path, thread: str) -> Path:
    found = sorted((home / "sessions").glob(f"*/*/*/rollout-*-{thread}.jsonl"))
    return (
        found[0] if found else home / "sessions" / "2026" / "12" / "04" / f"rollout-2026-12-04T09-06-19-{thread}.jsonl"
    )


def _earlier_total(path: Path) -> dict[str, int]:
    """Return the session's token totals its file already holds: a resume counts on from them, as Codex does."""
    total: dict[str, int] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            payload = json.loads(line).get("payload") or {}
            if payload.get("type") == "token_count":
                total = payload["info"]["total_token_usage"]
    return total


def _plus(usage: dict, earlier: dict[str, int]) -> dict:
    return {k: v + earlier.get(k, 0) if isinstance(v, int) else v for k, v in usage.items()}


def _record_calls(path: Path, earlier: dict[str, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        if model := os.environ.get("FAKE_MODEL", "gpt-5.1-codex"):
            file.write(json.dumps({"type": "turn_context", "payload": {"model": model}}) + "\n")
        for last, total in (*CALLS, CALLS[-1]):  # the last count repeated, as a rate-limit update repeats it
            info = {"total_token_usage": _plus(total, earlier), "last_token_usage": last}
            file.write(json.dumps({"type": "event_msg", "payload": {"type": "token_count", "info": info}}) + "\n")
        if recorded := os.environ.get("FAKE_ROLLOUT"):
            file.write(Path(recorded).read_text(encoding="utf-8"))


def _login(home: Path) -> dict:
    path = home / "auth.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _record_run(run: dict) -> None:
    if calls := os.environ.get("FAKE_CALLS"):
        with Path(calls).open("a", encoding="utf-8") as file:
            file.write(json.dumps(run) + "\n")


def _failing(lines: list[str], login: dict) -> list[str]:
    """Return the stream of a turn that `login`'s failed refresh stops."""
    command = {"id": "item_0", "type": "command_execution", "command": "ls", "status": "completed", "exit_code": 0}
    worked = [json.dumps({"type": "item.completed", "item": command})] if login.get("works") else []
    message = login["fails"]
    return [
        *lines[:2],
        *worked,
        json.dumps({"type": "error", "message": message}),
        json.dumps({"type": "turn.failed", "error": {"message": message}}),
    ]


def main() -> int:
    sys.stdout.reconfigure(newline="\n")  # LF on every platform, as the real CLI writes
    if sys.argv[1:] == ["--version"]:  # never recorded as a call
        sys.stdout.write(os.environ.get("FAKE_VERSION", "codex-cli 0.46.0") + "\n")
        return 0
    prompt = sys.stdin.read()
    args = sys.argv[1:]
    if record := os.environ.get("FAKE_RECORD"):
        recorded = {
            "argv": args,
            "prompt": prompt,
            "home": os.environ.get("CODEX_HOME"),
            "api_key": os.environ.get("CODEX_API_KEY"),
            "cwd": str(Path.cwd()),
        }
        Path(record).write_text(json.dumps(recorded), encoding="utf-8")
    home = _home()
    login = _login(home)
    _record_run({"argv": args, "prompt": prompt, "login": login})
    resumed = args[args.index("-") - 1] if args[:2] == ["exec", "resume"] else None
    if resumed is not None and not _rollout(home, resumed).is_file():
        sys.stderr.write(f"Error: thread/resume: thread/resume failed: no rollout found for thread id {resumed}\n")
        return 1
    earlier = _earlier_total(_rollout(home, resumed)) if resumed is not None else {}
    sys.stderr.write(os.environ.get("FAKE_STDERR", ""))
    sys.stderr.flush()
    lines = Path(os.environ["FAKE_STREAM"]).read_text(encoding="utf-8").splitlines()
    lines = _failing(lines, login) if "fails" in login else lines
    for i, line in enumerate(lines):
        if resumed is not None and json.loads(line).get("type") == "thread.started":
            line = json.dumps({"type": "thread.started", "thread_id": resumed})  # noqa: PLW2901 - a resume keeps its id
        if earlier and json.loads(line).get("type") == "turn.completed":  # the thread's whole usage, earlier included
            event = json.loads(line)
            line = json.dumps({**event, "usage": _plus(event["usage"], earlier)})  # noqa: PLW2901
        sys.stdout.write(line + "\n")
        sys.stdout.flush()
        if (thread := json.loads(line).get("thread_id")) is not None:
            _record_calls(_rollout(home, thread), earlier)
        if i == 0 and os.environ.get("FAKE_HANG"):
            time.sleep(3600)
    return 1 if "fails" in login else int(os.environ.get("FAKE_EXIT", "0"))


if __name__ == "__main__":
    raise SystemExit(main())
