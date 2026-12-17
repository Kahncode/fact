"""
Set up a clone of fact for development: `.fact/repo.yaml`'s setup, and the first step of running fact locally.

Each command is printed as `$ ...` before it runs, as the setup step logs its commands. pnpm runs with web/ as its
working directory: corepack picks the pnpm version from the `package.json` nearest the working directory (never
`--dir`), and the repository root has none, so `pnpm --dir web` from the root runs the latest pnpm, which refuses
web/'s pinned version (`ERR_PNPM_BAD_PM_VERSION`) once a newer one is released.
"""

import argparse
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STEPS: list[tuple[list[str], Path]] = [
    (["uv", "sync"], ROOT),
    # the hook every worktree shares (scripts/git_hook.py), and the tools its checks use
    (["uv", "run", "python", "scripts/git_hook.py"], ROOT),
    (["uv", "run", "pre-commit", "install-hooks"], ROOT),
    (["pnpm", "install", "--frozen-lockfile"], ROOT / "web"),
    # the pinned betterleaks, checked against its SHA-256, where the tests' scans find it (conftest.py), as CI does:
    # a test never downloads it; once installed, it is reused
    (["uv", "run", "--no-project", "python", "-I", "core/src/fact/core/betterleaks.py", ".tools"], ROOT),
    # the pinned Temporal CLI, the same way: the tests' dev server (testing/temporal_server.py)
    (["uv", "run", "--no-project", "python", "-I", "testing/temporal_cli.py", ".tools"], ROOT),
    # and the pinned time-skipping test server (`start_time_skipping`), which temporalio would otherwise download
    (["uv", "run", "--no-project", "python", "-I", "testing/temporal_test_server.py", ".tools"], ROOT),
]
HINTS = {"uv": "install uv", "pnpm": "corepack enable"}


def run(argv: list[str], cwd: Path) -> int:
    where = "" if cwd == ROOT else f"(in {cwd.relative_to(ROOT).as_posix()}/) "
    print(f"$ {where}{shlex.join(argv)}", flush=True)
    program = shutil.which(argv[0])
    if program is None:
        print(f"error: {argv[0]} is not on PATH ({HINTS[argv[0]]})", file=sys.stderr)
        return 1
    return subprocess.run([program, *argv[1:]], cwd=cwd, check=False).returncode  # noqa: S603


def main(argv: list[str] | None = None) -> int:
    # no arguments, so `--help` or a typo runs nothing
    argparse.ArgumentParser(description=__doc__.strip().split("\n\n")[0]).parse_args(argv)
    for step, cwd in STEPS:
        code = run(step, cwd)
        if code != 0:
            print(f"command exited with {code}", file=sys.stderr)
            return code
    return 0


if __name__ == "__main__":
    sys.exit(main())
