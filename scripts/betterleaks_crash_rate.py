"""
Count how often betterleaks crashes when many scans start at once: `python -I scripts/betterleaks_crash_rate.py 2.0.3`.

Temporary (gh:Kahncode/fact#1515), with `.github/workflows/betterleaks-crash-rate.yaml`, which runs it on Windows for
the version fact pinned and the one it moves to. Each scan is a `betterleaks stdin` of a short text, as fact's own.
`--cold` empties the folder where 1.x caches its compiled regex library before each round, as on a new machine.
"""

import argparse
import collections
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "core" / "src")]

from fact.core import betterleaks  # noqa: E402 - from the checkout, put on the path above
from fact.core.release_download import tools_dir  # noqa: E402

OLD, OLD_SHA256 = "1.10.1", "53d4b37635a999992fb8e1d79f8215279315cbb3b4139314289b69407e79143d"  # its windows_x64
TEXT = b"nothing secret here\n" * 20


def _binary(version: str) -> Path:
    if version == OLD:
        betterleaks.RELEASE_URL = betterleaks.RELEASE_URL.replace(betterleaks.VERSION, OLD)
        betterleaks.VERSION = OLD
        betterleaks.SHA256["windows_x64"] = OLD_SHA256
    return betterleaks.install(tools_dir(), betterleaks.host_platform())


def _scan(binary: Path) -> str:
    """Run one scan and return how it ended: `ok`, or its exit code and the first line it wrote."""
    command = [str(binary), "stdin", "--no-banner", "--log-level", "error", "--exit-code", "0"]
    done = subprocess.run(command, input=TEXT, capture_output=True, check=False)  # noqa: S603 - the pinned binary
    if done.returncode == 0:
        return "ok"
    error = done.stderr.decode(errors="replace")
    where = " in createChildModule" if "createChildModule" in error else ""
    return f"exit {done.returncode}{where}: {next(iter(error.splitlines()), 'no output')[:160]}"


def main() -> int:
    """Run the scans and print the counts, as a notice GitHub shows on the run."""
    parser = argparse.ArgumentParser(description=__doc__.strip().split("\n\n")[0])
    parser.add_argument("version", choices=[OLD, betterleaks.VERSION])
    parser.add_argument("--cold", action="store_true")
    parser.add_argument("--at-once", type=int, default=32)
    parser.add_argument("--seconds", type=float, default=60)
    options = parser.parse_args()
    binary = _binary(options.version)
    cache = Path(os.environ.get("LOCALAPPDATA", ROOT / "no-cache")) / "com.github.wasilibs"
    ends: collections.Counter[str] = collections.Counter()
    started = time.monotonic()
    with ThreadPoolExecutor(options.at_once) as pool:
        while time.monotonic() - started < options.seconds:
            if options.cold:
                shutil.rmtree(cache, ignore_errors=True)
            ends.update(pool.map(_scan, [binary] * options.at_once))
    crashes = ends.total() - ends["ok"]
    mode = "cold" if options.cold else "warm"
    seconds = time.monotonic() - started
    print(
        f"::notice title=betterleaks {options.version} {mode}::{crashes} of {ends.total()} scans failed,"
        f" {options.at_once} at once, in {seconds:.0f} s; {dict(ends)}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
