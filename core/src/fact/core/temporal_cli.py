"""
The pinned Temporal CLI, whose dev server `fact dev` and the tests (`temporal_server.start_local`) start.

`uv run --no-project python -I scripts/install_tools.py` puts it at `~/.fact/tools/temporal/<version>/`, downloaded by
the shared downloader (`fact.core.release_download`), its SHA-256 checked before it is extracted; once there, it is
reused. CI's install step (`.github/actions/tools`) and `scripts/setup.py` run it, so a test never downloads it, and
`fact dev` offers the same install to a person who has none (`fact.cli.dev_setup`). fact's
sandbox image holds the same version already (`.fact/sandboxes/python/Dockerfile`). Standard library only, as it runs
before the workspace is installed.
"""

import io
import platform
import tarfile
from pathlib import Path

from fact.core.release_download import fetch, write_executable

VERSION = "1.10.2"
# each release archive's, from the release's `checksums.txt`
SHA256 = {
    "darwin_amd64": "84bf3eadb793f8c20ec1703b26eca2233480257ea920ff5e48de1c5084328ee4",
    "darwin_arm64": "517b60d811253a8e2b109896ae6fbbd2f261d67bd07f8da85ba78e331f2bc0dc",
    "linux_amd64": "83393382bc386e64e6b18fd62e2f145662e38a130b075c9c71c4ff65eacf7894",
    "linux_arm64": "f56b84b9df7c2cccd066e6e6bced63692b15783b7876b456410cc3d7974fbcc3",
    "windows_amd64": "0fbdf9df7e1d5d024cd032d011c4b59215e90cc9123cec0caa03ec76b4bd23a2",
    "windows_arm64": "263efb2279d998d3de734636cfef091691253f9d4b8373a396c987056911b722",
}
PREINSTALLED = Path("/opt/temporal/temporal")  # fact's sandbox image's: nothing to install there
RELEASE_URL = f"https://github.com/temporalio/cli/releases/download/v{VERSION}"
ARCHES = {"x86_64": "amd64", "amd64": "amd64", "arm64": "arm64", "aarch64": "arm64"}


def asset(host: str) -> str:
    """Return the archive name of `host` (a key of `SHA256`)."""
    return f"temporal_cli_{VERSION}_{host}.tar.gz"


def installed_path(root: Path) -> Path:
    """Return where `install` puts this machine's CLI under `root`."""
    return root / "temporal" / VERSION / ("temporal.exe" if platform.system() == "Windows" else "temporal")


def install(root: Path) -> Path:
    """Download, check and install this machine's CLI under `root`, once."""
    path = installed_path(root)
    if path.is_file():
        return path
    host = f"{platform.system().lower()}_{ARCHES[platform.machine().lower()]}"
    archive = fetch(f"{RELEASE_URL}/{asset(host)}", SHA256[host])
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tarred:
        member = tarred.extractfile(path.name)
        if member is None:
            msg = f"{path.name} is not a file of {asset(host)}"
            raise RuntimeError(msg)
        executable = member.read()
    write_executable(path, executable)
    return path
