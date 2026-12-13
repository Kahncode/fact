"""
Stands in for `fact-harness <name>` in tests: a harness by the protocol, driven by a JSON script named by its argument.

The script's keys: `record` (a file each request is appended to), `raw` (lines for stdout), `events` (lines for the
events file), `session_files` (path -> text, written as the session's files), `delay` (seconds to sleep after the
events), `wait_for` (a file to wait for after the events, the test's go to end), `result` (the result to write, or none), `stderr`, `exit`. With `resume_check`, a request resuming a session
whose files are not there fails like an unknown session.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path


def main() -> int:
    sys.stdout.reconfigure(newline="\n")  # LF on every platform, as a real harness writes
    script = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    request = json.loads(Path(os.environ["FACT_HARNESS_REQUEST"]).read_text(encoding="utf-8"))
    with Path(script["record"]).open("a", encoding="utf-8") as record:
        record.write(json.dumps({"request": request, "cwd": str(Path.cwd()), "env": dict(os.environ)}) + "\n")
    resumed = request.get("resume_session_id") if script.get("resume_check") else None
    if resumed and not any(Path(p).is_file() and resumed in Path(p).name for p in script.get("session_files", {})):
        sys.stderr.write("No conversation found with session ID\n")
        return 1
    for line in script.get("raw", []):
        sys.stdout.write(line + "\n")
        sys.stdout.flush()
    sys.stderr.write(script.get("stderr", ""))
    with Path(os.environ["FACT_HARNESS_EVENTS"]).open("a", encoding="utf-8", newline="\n") as events:
        for line in script.get("events", []):
            events.write(line + "\n")
            events.flush()
    for argv in script.get("commands", []):
        subprocess.run(argv, check=True)  # noqa: S603 - the test's own commands
    time.sleep(script.get("delay", 0))
    if script.get("wait_for"):
        released, deadline = Path(script["wait_for"]), time.monotonic() + 30  # a test that never releases still ends
        while not released.exists() and time.monotonic() < deadline:
            time.sleep(0.005)
    for path, text in script.get("session_files", {}).items():
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(text, encoding="utf-8", newline="\n")
    if script.get("result") is not None:
        Path(os.environ["FACT_HARNESS_RESULT"]).write_text(json.dumps(script["result"]), encoding="utf-8")
    return int(script.get("exit", 0))


if __name__ == "__main__":
    raise SystemExit(main())
