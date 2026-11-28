"""
Manual check: run Claude Code on a prompt in a temporary folder and print the result.

uv run python -m fact.worker.harnesses "reply with OK" --model haiku
"""

import argparse
import asyncio
import tempfile
from pathlib import Path

from fact.core.settings import get_settings
from fact.core.types import WorkspaceHandle
from fact.worker.harnesses.base import HarnessRequest
from fact.worker.harnesses.claude_code import ClaudeCodeHarness
from fact.worker.runners import LocalRunner


async def _main(prompt: str, model: str | None, max_turns: int) -> int:
    with tempfile.TemporaryDirectory(prefix="fact-harness-") as tmp:
        folder = Path(tmp)
        transcript = folder / "transcript.jsonl"
        handle = WorkspaceHandle(run_id="manual", root=str(folder), task_queue="manual")
        request = HarnessRequest(prompt=prompt, handle=handle, model=model, max_turns=max_turns)
        result = await ClaudeCodeHarness(LocalRunner(get_settings())).run(request, transcript)
        lines = len(transcript.read_text(encoding="utf-8").splitlines())
    print(f"session_id:    {result.session_id}")  # noqa: T201
    u = result.usage
    cost = "unknown" if u.cost_usd is None else f"{u.cost_usd:.6f}"
    print(f"cost_usd:      {cost}")  # noqa: T201
    cache = f"cache read {u.cache_read_tokens}, write {u.cache_write_tokens}"
    print(f"tokens in/out: {u.tokens_in}/{u.tokens_out} ({cache})")  # noqa: T201
    print(f"stop_reason:   {result.stop_reason} (exit {result.exit_code}, turns {result.num_turns})")  # noqa: T201
    print(f"peak context:  {u.peak_context_tokens}")  # noqa: T201
    print(f"transcript:    {lines} lines")  # noqa: T201
    print(f"final_message: {result.final_message}")  # noqa: T201
    return 1 if result.is_error else 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("prompt", nargs="?", default="reply with OK")
    parser.add_argument("--model", default=None)
    parser.add_argument("--max-turns", type=int, default=2)
    args = parser.parse_args()
    raise SystemExit(asyncio.run(_main(args.prompt, args.model, args.max_turns)))


if __name__ == "__main__":
    main()
