"""
Stands in for `claude` in tests: records argv and stdin, replays a stream-json fixture, then exits.

Driven by environment variables: FAKE_STREAM (fixture to replay), FAKE_RECORD (file for argv, prompt and env),
FAKE_EXIT (exit code), FAKE_STDERR (text for stderr), FAKE_HANG (sleep forever after the first line),
FAKE_SKIP_STDIN (exit at once without reading stdin), FAKE_LONG_LINE (print a line of that many bytes first).

Given the stream-json control request `initialize` on stdin, it answers with FAKE_INITIALIZE (a fixture of Claude
Code's answer) and exits, recording nothing: the commands a session lists before it runs.

With CLAUDE_CONFIG_DIR set it keeps a session store there, as Claude Code does: each session id it replays is saved
as `projects/<cwd, every character but letters and digits as ->/<id>.jsonl`, and `--resume <id>` fails as Claude Code
does when that session is not in the store.
"""

import json
import os
import re
import sys
import time
from pathlib import Path


def _session_store() -> Path | None:
    config = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(config) / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(Path.cwd())) if config else None


def _resumable(argv: list[str]) -> bool:
    store = _session_store()
    if store is None or "--resume" not in argv:
        return True
    return (store / f"{argv[argv.index('--resume') + 1]}.jsonl").is_file()


def _save_sessions(lines: list[str]) -> None:
    store = _session_store()
    if store is None:
        return
    store.mkdir(parents=True, exist_ok=True)
    for line in lines:
        if isinstance(sid := json.loads(line).get("session_id"), str):
            (store / f"{sid}.jsonl").write_text(f"{line}\n", encoding="utf-8")


def main() -> int:
    sys.stdout.reconfigure(newline="\n")  # LF on every platform, as the real CLI writes
    if os.environ.get("FAKE_SKIP_STDIN"):
        return 1
    prompt = sys.stdin.read()
    if '"control_request"' in prompt and "--input-format" in sys.argv:
        sys.stdout.write(Path(os.environ["FAKE_INITIALIZE"]).read_text(encoding="utf-8"))
        return 0
    if record := os.environ.get("FAKE_RECORD"):
        recorded = {
            "argv": sys.argv[1:],
            "prompt": prompt,
            "disable_auto_memory": os.environ.get("CLAUDE_CODE_DISABLE_AUTO_MEMORY"),
            "oauth_token": os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"),
            "config_dir": os.environ.get("CLAUDE_CONFIG_DIR"),
            "entrypoint": os.environ.get("CLAUDE_CODE_ENTRYPOINT"),
            "cwd": str(Path.cwd()),
        }
        Path(record).write_text(json.dumps(recorded), encoding="utf-8")
    if not _resumable(sys.argv):
        sys.stderr.write("No conversation found with session ID\n")
        return 1
    sys.stderr.write(os.environ.get("FAKE_STDERR", ""))
    sys.stderr.flush()
    lines = (
        Path(os.environ["FAKE_STREAM"]).read_text(encoding="utf-8").splitlines() if "FAKE_STREAM" in os.environ else []
    )
    if long := int(os.environ.get("FAKE_LONG_LINE", "0")):
        sys.stdout.write("x" * long + "\n")
    for i, line in enumerate(lines):
        sys.stdout.write(line + "\n")
        sys.stdout.flush()
        if i == 0 and os.environ.get("FAKE_HANG"):
            time.sleep(3600)
    _save_sessions(lines)
    return int(os.environ.get("FAKE_EXIT", "0"))


if __name__ == "__main__":
    raise SystemExit(main())
