"""
A fake `claude -p --input-format stream-json --replay-user-messages` for a batch session that takes instructions.

It records its argv to `FAKE_ARGV`, echoes each user message it reads (`isReplay`). After the prompt it "runs a tool"
that ends once `FAKE_TAKES` more user messages (default 0) have arrived, taking each into the turn (echoed, then
heard), and ends the turn with a `result` whose structured answer lists what it heard. The order is fixed by stdin,
never by a clock. A message after that starts a turn of its own. It exits when its stdin closes.
"""

import json
import os
import sys
from pathlib import Path

SESSION = "6b1c7c3e-0d8e-4b8a-9a3f-1c2d3e4f5a6b"


def out(message: dict) -> None:
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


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
    takes = int(os.environ.get("FAKE_TAKES", "0"))
    line = sys.stdin.readline()
    while line:
        echo(line)
        if turns == 0:
            out({"type": "system", "subtype": "init", "session_id": SESSION, "cwd": str(Path.cwd())})
            while len(heard) < takes and (more := sys.stdin.readline()):  # a tool runs until they arrive
                heard.append(echo(more))
        result(heard, turns)
        turns += 1
        line = sys.stdin.readline()


main()
