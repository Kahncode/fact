"""
Stands in for `claude -p --input-format stream-json --replay-user-messages` in tests: answers each message as a turn.

Each start appends `{"pid", "argv", "cwd"}` to the file FAKE_STARTS names. The session is `--resume`'s, else FAKE_SESSION.
Each message on stdin gets: an `init`, the message echoed (`isReplay`), the reply text, the `StructuredOutput` call
and a `result` whose `structured_output` is `{"turn": <this process's turn>}`, with running totals
of `duration_api_ms` (100 per turn) and `total_cost_usd`, as Claude Code's. A message saying `hang` is never answered.
With CLAUDE_CONFIG_DIR set the session's file is kept in its store, as Claude Code does. Exits at stdin's end.
A `control_request` (`initialize`) gets its `control_response`, and its request is appended to the file FAKE_INITS
names, when set, as `{"pid", "request"}`.
"""

import json
import os
import re
import sys
import time
from pathlib import Path


def _emit(message: dict) -> None:
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def _save(session: str, line: str) -> None:
    config = os.environ.get("CLAUDE_CONFIG_DIR")
    if not config:
        return
    store = Path(config) / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(Path.cwd()))
    store.mkdir(parents=True, exist_ok=True)
    with (store / f"{session}.jsonl").open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def _initialized(sent: dict) -> None:
    if inits := os.environ.get("FAKE_INITS"):
        with Path(inits).open("a", encoding="utf-8") as f:
            f.write(json.dumps({"pid": os.getpid(), "request": sent["request"]}) + "\n")
    commands = [{"name": "plan-it", "description": "A skill"}]
    answer = {"subtype": "success", "request_id": sent["request_id"], "response": {"commands": commands}}
    _emit({"type": "control_response", "response": answer})


def main() -> int:
    sys.stdout.reconfigure(newline="\n")
    argv = sys.argv[1:]
    with Path(os.environ["FAKE_STARTS"]).open("a", encoding="utf-8") as f:
        f.write(json.dumps({"pid": os.getpid(), "argv": argv, "cwd": str(Path.cwd())}) + "\n")
    session = argv[argv.index("--resume") + 1] if "--resume" in argv else os.environ["FAKE_SESSION"]
    turn = 0
    for line in sys.stdin:
        if not line.strip():
            continue
        sent = json.loads(line)
        if sent.get("type") == "control_request":
            _initialized(sent)
            continue
        text = sent["message"]["content"]
        _emit({"type": "system", "subtype": "init", "session_id": session, "claude_code_version": "2.1.331"})
        _emit({**sent, "session_id": session, "parent_tool_use_id": None, "isReplay": True})
        _save(session, line.strip())
        if "hang" in text:
            time.sleep(3600)
        turn += 1
        mid = f"msg_{os.getpid()}_{turn}"
        usage = {"input_tokens": 1, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 2}
        reply = {"type": "text", "text": f"reply {turn} to {text}"}
        answer = {"type": "tool_use", "id": f"t{turn}", "name": "StructuredOutput", "input": {"turn": turn}}
        for block in (reply, answer):
            inner = {"id": mid, "role": "assistant", "model": "claude-opus-5-5", "content": [block], "usage": usage}
            _emit({"type": "assistant", "message": inner, "parent_tool_use_id": None, "session_id": session})
        _emit(
            {
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "num_turns": 1,
                "result": "",
                "session_id": session,
                "duration_api_ms": 100 * turn,
                "total_cost_usd": 0.01 * turn,
                "usage": usage,
                "structured_output": {"turn": turn},
            }
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
