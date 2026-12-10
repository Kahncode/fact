"""
A fake `claude -p --input-format stream-json --replay-user-messages` for a batch session that takes instructions.

It records its argv to `FAKE_ARGV`, echoes each user message it reads (`isReplay`). After the prompt it "runs a tool"
for `FAKE_TOOL_S` seconds, taking any user message that arrives meanwhile into the turn (echoed, then heard), and ends
the turn with a `result` whose structured answer lists what it heard. A message after that starts a turn of its own.
It exits when its stdin closes.
"""

import json
import os
import select
import sys
import time
from pathlib import Path

SESSION = "6b1c7c3e-0d8e-4b8a-9a3f-1c2d3e4f5a6b"


def out(message: dict) -> None:
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


_buffer = bytearray()


def readline(timeout: float | None) -> str | None:
    """Return the next stdin line; '' at its end; None when none came within `timeout` (unbuffered, for `select`)."""
    deadline = None if timeout is None else time.monotonic() + timeout
    while b"\n" not in _buffer:
        left = None if deadline is None else max(deadline - time.monotonic(), 0)
        if not select.select([sys.stdin.fileno()], [], [], left)[0]:
            return None
        chunk = os.read(sys.stdin.fileno(), 1 << 16)
        if not chunk:
            return ""
        _buffer.extend(chunk)
    at = _buffer.index(b"\n") + 1
    line = bytes(_buffer[:at]).decode("utf-8")
    del _buffer[:at]
    return line


def echo(line: str) -> str:
    message = json.loads(line)
    out(
        {
            "type": "user",
            "isReplay": True,
            "uuid": message["uuid"],
            "session_id": SESSION,
            "message": message["message"],
        }
    )
    return message["message"]["content"]


def result(heard: list[str], index: int) -> None:
    out(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "num_turns": 1,
            "session_id": SESSION,
            "result": "done",
            "structured_output": {"heard": heard},
            "queued_turn_count": 0,
            "result_index": index,
        }
    )


def main() -> None:
    Path(os.environ["FAKE_ARGV"]).write_text(json.dumps(sys.argv[1:]), encoding="utf-8")
    heard: list[str] = []
    turns = 0
    line = readline(None)
    while line:
        echo(line)
        if turns == 0:
            out({"type": "system", "subtype": "init", "session_id": SESSION, "cwd": str(Path.cwd())})
        deadline = time.monotonic() + float(os.environ.get("FAKE_TOOL_S", "0.5"))
        while (left := deadline - time.monotonic()) > 0:  # a tool runs; a message meanwhile joins this turn
            more = readline(left)
            if more is None:
                break
            if not more:
                break
            heard.append(echo(more))
        result(heard, turns)
        turns += 1
        line = readline(None)


main()
