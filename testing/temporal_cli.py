"""
The pinned Temporal CLI, whose dev server the tests start (`temporal_server.start_local`), installed ahead of them.

`uv run --no-project python -I testing/temporal_cli.py .tools` puts it at `.tools/temporal/<version>/`, its SHA-256
checked before it is extracted; once there, it is reused. CI and `scripts/setup.py` run it, so a test never downloads
it. fact's sandbox image holds the same version already (`.fact/sandboxes/python/Dockerfile`). Standard library only,
as it runs before the workspace is installed.
"""

import hashlib
import io
import platform
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

VERSION = "1.10.1"
# each release archive's, from the release's `checksums.txt`
SHA256 = {
    "darwin_amd64": "8ec6c513ad2177de4eb15d2cb17a4fe5070e6078afd7f80bdfcc37fae459d3c4",
    "darwin_arm64": "94f7f982b26438e8abbde6000ba471b694be6a2413b31f6162f87a9f9c48c738",
    "linux_amd64": "4c1500e2ce2d4de136e5fe8852d9b7f82eb62f19b6b383b3e0c040519a9d20b1",
    "linux_arm64": "2f748e9411b37c9cabb57f1f08e37765388c12b5534432c7aea28b593df9145d",
    "windows_amd64": "36a9c7355cce5c8bcf9469c1a679bef764545c62f154570b2a35e2a8fc61f4e2",
    "windows_arm64": "4665694b5eda0ebf786a12d256500d147e1a158d621e38e05d5d91ca3f190841",
}
PREINSTALLED = Path("/opt/temporal/temporal")  # fact's sandbox image's: nothing to install there
RELEASE_URL = f"https://github.com/temporalio/cli/releases/download/v{VERSION}"
ARCHES = {"x86_64": "amd64", "amd64": "amd64", "arm64": "arm64", "aarch64": "arm64"}
DOWNLOAD_TIMEOUT_S = 120


def installed_path(root: Path) -> Path:
    """Return where `install` puts this machine's CLI under `root`."""
    return root / "temporal" / VERSION / ("temporal.exe" if platform.system() == "Windows" else "temporal")


def install(root: Path) -> Path:
    """Download, check and install this machine's CLI under `root`, once."""
    path = installed_path(root)
    if path.is_file():
        return path
    host = f"{platform.system().lower()}_{ARCHES[platform.machine().lower()]}"
    asset = f"temporal_cli_{VERSION}_{host}.tar.gz"
    with urllib.request.urlopen(f"{RELEASE_URL}/{asset}", timeout=DOWNLOAD_TIMEOUT_S) as response:  # noqa: S310 - https
        archive = response.read()
    digest = hashlib.sha256(archive).hexdigest()
    if digest != SHA256[host]:
        msg = f"{asset} has SHA-256 {digest}, not the pinned {SHA256[host]}"
        raise RuntimeError(msg)
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tarred:
        member = tarred.extractfile(path.name)
        if member is None:
            msg = f"{path.name} is not a file of {asset}"
            raise RuntimeError(msg)
        executable = member.read()
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".partial")
    partial.write_bytes(executable)
    partial.chmod(0o755)
    partial.replace(path)  # whole or not there at all
    return path


if __name__ == "__main__":
    cli = PREINSTALLED if PREINSTALLED.is_file() else install(Path(sys.argv[1]))
    subprocess.run([cli, "--version"], check=True)  # noqa: S603 - the binary just checked
