"""
Fail when the root `AGENTS.md` is over 32 KiB (AGENTS.md, Critical rules, Quality gates).

    uv run python scripts/agents_size.py

Codex keeps only the first 32 KiB of an instructions file and Claude Code cuts one it loads on demand, so `AGENTS.md`
holds the rules and pointers every agent needs and the detail lives in the README or doc that owns it. It prints
`AGENTS.md: N bytes (limit 32768)` and exits 1 when over; otherwise it prints nothing and exits 0. CI's `lint` job (on a
pull request that changes only `AGENTS.md` too), pre-commit and `scripts/check.py lint` run it.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIMIT = 32 * 1024


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip().split("\n\n")[0])
    parser.add_argument("--root", type=Path, default=ROOT, help="the repository root (default: this checkout)")
    args = parser.parse_args(argv)
    size = (args.root / "AGENTS.md").stat().st_size
    if size > LIMIT:
        print(f"AGENTS.md: {size} bytes (limit {LIMIT})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
