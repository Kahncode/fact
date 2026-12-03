"""
Manual check: run a harness on a prompt in a temporary folder, as the runner would, and print its result.

uv run python -m fact.harness.manual "reply with OK" --model haiku
"""

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from fact.core.harness_protocol import EVENTS_ENV, REQUEST_ENV, RESULT_ENV, HarnessRequest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("prompt", nargs="?", default="reply with OK")
    parser.add_argument("--harness", default="claude-code")
    parser.add_argument("--model", default=None)
    parser.add_argument("--max-turns", type=int, default=2)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="fact-harness-") as tmp:
        folder = Path(tmp)
        request = HarnessRequest(prompt=args.prompt, model=args.model, max_turns=args.max_turns)
        (folder / "request.json").write_text(request.model_dump_json(), encoding="utf-8")
        env = os.environ | {
            REQUEST_ENV: str(folder / "request.json"),
            EVENTS_ENV: str(folder / "events.jsonl"),
            RESULT_ENV: str(folder / "result.json"),
        }
        argv = [sys.executable, "-m", "fact.harness.cli", args.harness]
        raw = subprocess.run(argv, cwd=folder, env=env, capture_output=True, text=True, check=False)  # noqa: S603
        events = (folder / "events.jsonl").read_text(encoding="utf-8") if (folder / "events.jsonl").exists() else ""
        result = (folder / "result.json").read_text(encoding="utf-8") if (folder / "result.json").exists() else ""
    summary = f"exit code {raw.returncode}, {len(raw.stdout.splitlines())} raw lines, {len(events.splitlines())} events"
    print(summary)  # noqa: T201
    print(raw.stderr, result, sep="\n")  # noqa: T201


if __name__ == "__main__":
    main()
