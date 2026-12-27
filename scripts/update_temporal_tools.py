"""
Pin the Temporal servers the tests start to the versions the locked `temporalio` starts by default.

`uv run --no-project python -I scripts/update_temporal_tools.py` reads `temporalio`'s version in `uv.lock`, asks Temporal
which time-skipping test server and which CLI that SDK downloads, and when one differs from its pin writes the new
version and the SHA-256s its release publishes into the pin (`testing/temporal_test_server.py`,
`core/src/fact/core/temporal_cli.py`) and the version into the sandbox image (`.fact/sandboxes/python/Dockerfile`). Pins that
match change nothing. `.github/workflows/temporal-tools.yaml` runs it on Dependabot's pull requests. Standard library
only: it needs no workspace.
"""

import json
import re
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "core" / "src"), str(ROOT / "testing")]

import temporal_test_server  # noqa: E402
from fact.core import temporal_cli  # noqa: E402 - from the checkout, put on the path above
from fact.core.release_download import download  # noqa: E402

DOCKERFILE = ".fact/sandboxes/python/Dockerfile"


@dataclass(frozen=True)
class Tool:
    name: str  # in Temporal's download API
    pin: str  # the file that holds its version and SHA-256s
    image_arg: str  # the Dockerfile's version argument
    version: str
    release_url: str
    checksums: str  # the release's list of SHA-256s
    assets: dict[str, str]  # each pinned SHA-256 and the archive it is of


TOOLS = (
    Tool(
        name="temporal-test-server",
        pin="testing/temporal_test_server.py",
        image_arg="TEMPORAL_TEST_SERVER_VERSION",
        version=temporal_test_server.VERSION,
        release_url=temporal_test_server.RELEASE_URL,
        checksums="SHA256SUMS",
        assets={sha: temporal_test_server.asset(release) for release, sha in temporal_test_server.SHA256.items()},
    ),
    Tool(
        name="cli",
        pin="core/src/fact/core/temporal_cli.py",
        image_arg="TEMPORAL_CLI_VERSION",
        version=temporal_cli.VERSION,
        release_url=temporal_cli.RELEASE_URL,
        checksums="checksums.txt",
        assets={sha: temporal_cli.asset(host) for host, sha in temporal_cli.SHA256.items()},
    ),
)


def sdk_version(root: Path) -> str:
    """Return the version of `temporalio` that `uv.lock` holds."""
    packages = tomllib.loads((root / "uv.lock").read_text(encoding="utf-8"))["package"]
    return next(package["version"] for package in packages if package["name"] == "temporalio")


def default_version(tool: Tool, sdk: str, get: Callable[[str], bytes]) -> str:
    """Return the version of `tool` that `temporalio` `sdk` downloads by default."""
    query = f"arch=amd64&platform=linux&sdk-name=sdk-python&sdk-version={sdk}"
    archive = json.loads(get(f"https://temporal.download/{tool.name}/default?{query}"))["archiveUrl"]
    found = re.search(r"/v(\d+\.\d+\.\d+)/", archive)
    if found is None:
        msg = f"no version in {archive}, Temporal's default {tool.name} for temporalio {sdk}"
        raise RuntimeError(msg)
    return found[1]


def _replace(path: Path, replacements: dict[str, str]) -> None:
    """Replace each text, which `path` must hold once, keeping the file's line endings."""
    text = path.read_text(encoding="utf-8", newline="")
    for old, new in replacements.items():
        if text.count(old) != 1:
            msg = f"{path} holds {old!r} {text.count(old)} times, not once"
            raise RuntimeError(msg)
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8", newline="")


def update(root: Path, tool: Tool, version: str, get: Callable[[str], bytes]) -> None:
    """Pin `tool` to `version` under `root`; an archive its release does not list fails before anything is written."""
    listed = get(f"{tool.release_url.replace(tool.version, version)}/{tool.checksums}").decode()
    checksums = {name.removeprefix("./"): sha for sha, name in (line.split() for line in listed.splitlines() if line)}
    shas = {old: checksums[asset.replace(tool.version, version)] for old, asset in tool.assets.items()}
    _replace(root / tool.pin, {f'VERSION = "{tool.version}"': f'VERSION = "{version}"', **shas})
    _replace(root / DOCKERFILE, {f"ARG {tool.image_arg}={tool.version}": f"ARG {tool.image_arg}={version}"})


def main() -> int:
    sdk = sdk_version(ROOT)
    for tool in TOOLS:
        version = default_version(tool, sdk, download)
        if version != tool.version:
            update(ROOT, tool, version, download)
        print(f"{tool.name}: {tool.version} -> {version} (temporalio {sdk})", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
