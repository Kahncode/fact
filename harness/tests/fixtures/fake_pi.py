"""
Stands in for `pi` in tests: records each call, keeps session files as Pi does, replays a stream, then exits.

Driven by environment variables: FAKE_RECORD (a JSON-lines file: one line per call, its argv and prompt),
FAKE_STREAMS (JSON: a list of streams, each a list of events; the n-th call replays the n-th, the last once they run
out), FAKE_EXIT (exit code), FAKE_STDERR (text for stderr), FAKE_VERSION (what `--version` prints). In `--mode rpc` it
answers `get_commands` with Pi 1.10's answer listing a skill and an extension's command, never recorded as a call.

Like Pi, it starts with the session header: a new session (`--session-id`) gets its file `<session dir>/<time>_<id>.jsonl`
holding that header; `--session <file>` reads the id from the file's header and fails as Pi does when the header's
working directory is gone.
"""

import json
import os
import sys
from pathlib import Path

COMMANDS = [
    {
        "name": "skill:hello",
        "description": "Say hello to someone",
        "source": "skill",
        "sourceInfo": {"scope": "project"},
    },
    {"name": "fix-tests", "description": "Fix failing tests", "source": "prompt", "sourceInfo": {"scope": "project"}},
    {"name": "plan", "description": "Plan mode", "source": "extension", "sourceInfo": {"scope": "user"}},
]


def _arg(argv: list[str], flag: str) -> str | None:
    return argv[argv.index(flag) + 1] if flag in argv else None


def _session(argv: list[str]) -> str | None:
    """Return the session id, writing a new session's file; None after reporting a session Pi could not open."""
    if (path := _arg(argv, "--session")) is not None:
        header = json.loads(Path(path).read_text(encoding="utf-8").splitlines()[0])
        if not Path(header["cwd"]).is_dir():
            sys.stderr.write(f"Error: the session's working directory {header['cwd']} no longer exists\n")
            return None
        return header["id"]
    session_id = _arg(argv, "--session-id") or "no-id"
    folder = Path(_arg(argv, "--session-dir") or ".")
    header = {"type": "session", "version": 3, "id": session_id, "cwd": str(Path.cwd())}
    (folder / f"2026-12-04T10-00-00-000Z_{session_id}.jsonl").write_text(json.dumps(header) + "\n", encoding="utf-8")
    return session_id


def main() -> int:
    argv = sys.argv[1:]
    if argv == ["--version"]:  # FAKE_VERSION: what it prints, nothing when empty; never recorded as a call
        print(os.environ.get("FAKE_VERSION", "0.74.0"))  # noqa: T201
        return 0
    prompt = sys.stdin.read()
    if _arg(argv, "--mode") == "rpc" and '"get_commands"' in prompt:
        answer = {"type": "response", "command": "get_commands", "success": True, "data": {"commands": COMMANDS}}
        sys.stdout.write(json.dumps(answer) + "\n")
        return 0
    record = Path(os.environ["FAKE_RECORD"])
    calls = len(record.read_text(encoding="utf-8").splitlines()) if record.exists() else 0
    with record.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"argv": argv, "prompt": prompt, "cwd": str(Path.cwd())}) + "\n")
    sys.stderr.write(os.environ.get("FAKE_STDERR", ""))
    if (session_id := _session(argv)) is None:
        return 1
    streams = json.loads(os.environ.get("FAKE_STREAMS", "[[]]"))
    header = {"type": "session", "version": 3, "id": session_id, "cwd": str(Path.cwd())}
    for event in [header, *streams[min(calls, len(streams) - 1)]]:
        print(json.dumps(event), flush=True)  # noqa: T201
    return int(os.environ.get("FAKE_EXIT", "0"))


if __name__ == "__main__":
    raise SystemExit(main())
