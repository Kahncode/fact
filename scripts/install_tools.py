"""
Install the pinned tools the tests use, ahead of them, into `~/.fact/tools`: `python -I scripts/install_tools.py`.

Each one through the shared downloader (`fact.core.release_download`: retried, its SHA-256 checked), and only when it is
not there yet, so a folder restored from CI's cache downloads nothing. The folder is the machine's, shared by every
checkout (`release_download.tools_dir`). Naming tools installs only those (all by default):

- `betterleaks` (`fact.core.betterleaks`), which the tests' scans use (conftest.py);
- `temporal-cli` (`testing/temporal_cli.py`), whose dev server `testing/temporal_server.py` starts;
- `temporal-test-server` (`testing/temporal_test_server.py`), the time-skipping server.

A tool an image installed already (fact's sandbox) is used as it is. CI's install step (`.github/actions/tools`) and
`scripts/setup.py` run it. Standard library only, as it runs before the workspace is installed
(`uv run --no-project`): it imports the pins from the checkout itself.
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "core" / "src"), str(ROOT / "testing")]

import temporal_cli  # noqa: E402
import temporal_test_server  # noqa: E402
from fact.core import betterleaks  # noqa: E402 - from the checkout, put on the path above
from fact.core.release_download import tools_dir  # noqa: E402


def _betterleaks(root: Path) -> tuple[str, Path]:
    platform = betterleaks.host_platform()
    name = "betterleaks.exe" if platform.startswith("windows") else "betterleaks"
    preinstalled = betterleaks.install_dir(betterleaks.PREINSTALLED, platform) / name
    if preinstalled.is_file():
        return betterleaks.VERSION, preinstalled
    return betterleaks.VERSION, betterleaks.install(root, platform)


def _temporal_cli(root: Path) -> tuple[str, Path]:
    preinstalled = temporal_cli.PREINSTALLED
    return temporal_cli.VERSION, preinstalled if preinstalled.is_file() else temporal_cli.install(root)


def _temporal_test_server(root: Path) -> tuple[str, Path]:
    preinstalled = temporal_test_server.PREINSTALLED
    return temporal_test_server.VERSION, preinstalled if preinstalled.is_file() else temporal_test_server.install(root)


TOOLS = {
    "betterleaks": _betterleaks,
    "temporal-cli": _temporal_cli,
    "temporal-test-server": _temporal_test_server,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip().split("\n\n")[0])
    parser.add_argument("tools", nargs="*", help=f"the tools to install, of {', '.join(TOOLS)} (default: all)")
    options = parser.parse_args(argv)
    if unknown := [name for name in options.tools if name not in TOOLS]:
        parser.error(f"no tool named {', '.join(unknown)}; the tools are {', '.join(TOOLS)}")
    for name in options.tools or list(TOOLS):
        version, path = TOOLS[name](tools_dir())
        print(f"{name} {version}: {path}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
