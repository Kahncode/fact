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

VERSION = "1.11.0"
# each release archive's, from the release's `checksums.txt`
SHA256 = {
    "darwin_amd64": "37104a50e2bfac436ae0f618720e351639e968f1dc961050a4bcf80ed3e562d4",
    "darwin_arm64": "ee09e808724092234551f530452f578e26622813b69815bb6af202f3dd7f31c2",
    "linux_amd64": "aa4f18975ef08c367052549568e06f94038a6c3755c4581fa1556f5eb62fa24f",
    "linux_arm64": "5d95ec183531597b140f330c6b0ad8be711936fec8e83cc0b4334f4a454f7bd3",
    "windows_amd64": "f24cc086594d0527a12eba3d35081996ba592e73c16b2021fb3687f893e8edbe",
    "windows_arm64": "7d4ccc28a96f7b2950b1e21bd69226a0e5037a480b8f6444b73760623a8e3067",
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
