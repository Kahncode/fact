"""
Scan the staged changes for secrets: `uv run python scripts/staged_secrets.py` (the pre-commit hook).

It runs the pinned betterleaks installed ahead (`fact.core.betterleaks.installed`: the sandbox image's, else the one
`scripts/setup.py` puts in `~/.fact/tools`) on `git diff --cached`, as betterleaks' own hook does, with fact's config only,
as CI scans the commits. That hook instead builds betterleaks with a Go toolchain it downloads, which was most of the time
a run's setup took. Exits 1 on a finding, shown redacted, or when git or betterleaks fails.
"""

import subprocess
import sys
from pathlib import Path

from fact.core import betterleaks

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / ".github" / "betterleaks.toml"
DIFF = ["git", "diff", "--cached", "--no-ext-diff", "--no-textconv", "--no-color", "--src-prefix=a/", "--dst-prefix=b/"]
SCAN = ["stdin", "--git-diff", "--redact", "--no-allow-signatures", "--no-banner"]


def main() -> int:
    try:
        binary = betterleaks.installed()
    except betterleaks.BetterleaksError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    diff = subprocess.run(DIFF, stdout=subprocess.PIPE, check=False)  # noqa: S603
    if diff.returncode != 0:
        return 1
    argv = [binary, *SCAN, "--config", CONFIG]
    return 1 if subprocess.run(argv, input=diff.stdout, check=False).returncode else 0  # noqa: S603


if __name__ == "__main__":
    sys.exit(main())
