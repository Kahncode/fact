"""
The pinned Temporal time-skipping test server (`temporal_server.start_time_skipping`), installed ahead of the tests.

`uv run --no-project python -I testing/temporal_test_server.py .tools` puts it at `.tools/temporal-test-server/<version>/`,
its SHA-256 checked before it is extracted; once there, it is reused. CI and `scripts/setup.py` run it, so a test never
downloads it, nor lets temporalio download one. fact's sandbox image holds the same version already
(`.fact/sandboxes/python/Dockerfile`, which `testing/test_temporal_server.py` checks). It is a native binary of Temporal's
Java SDK, released with it. Standard library only, as it runs before the workspace is installed.
"""

import hashlib
import io
import platform
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

VERSION = "1.41.1"
# each release archive's, from the release's `SHA256SUMS`
SHA256 = {
    "linux_amd64": "f577ffaa80e775a854a68ef47768f97337ecdf4a3f16dfd8d51cb3aa73bd9056",
    "linux_arm64": "8b9813a69405869953c7f2e7d9df013f4460a073b4f6b0efeb2b8b643cd71c7c",
    "macOS_amd64": "0feca672941379cd92265e1b6ef99384915bbff7f3384fa0ce8ef9d4e5279778",
    "macOS_arm64": "ab048e92e846e062adbebbb8e7c825f17bef1fa8d89c2bc2d1c419e775b68a22",
    "windows_amd64": "b642528373cf5b7195d3e6889a9bc534af83ca0d27be991f0da3997a836997ed",
}
PREINSTALLED = Path("/opt/temporal/temporal-test-server")  # fact's sandbox image's: nothing to install there
RELEASE_URL = f"https://github.com/temporalio/sdk-java/releases/download/v{VERSION}"
SYSTEMS = {"Linux": "linux", "Darwin": "macOS", "Windows": "windows"}
ARCHES = {"x86_64": "amd64", "amd64": "amd64", "arm64": "arm64", "aarch64": "arm64"}
DOWNLOAD_TIMEOUT_S = 120


def host() -> str:
    """Return this machine's release name, such as `linux_amd64`."""
    return f"{SYSTEMS[platform.system()]}_{ARCHES[platform.machine().lower()]}"


def installed_path(root: Path) -> Path:
    """Return where `install` puts this machine's server under `root`."""
    name = "temporal-test-server.exe" if platform.system() == "Windows" else "temporal-test-server"
    return root / "temporal-test-server" / VERSION / name


def asset(release: str) -> str:
    """Return the archive name of `release` (a key of `SHA256`): a zip for Windows, a tarball for the others."""
    return f"temporal-test-server_{VERSION}_{release}.{'zip' if release.startswith('windows') else 'tar.gz'}"


def unpack(archive: bytes, release: str, path: Path) -> None:
    """Check `archive`'s SHA-256 against the pin of `release`, then write its server to `path`, whole or not at all."""
    name = asset(release)
    digest = hashlib.sha256(archive).hexdigest()
    if digest != SHA256[release]:
        msg = f"{name} has SHA-256 {digest}, not the pinned {SHA256[release]}"
        raise RuntimeError(msg)
    member = f"temporal-test-server_{VERSION}_{release}/{path.name}"
    if name.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
            executable = zipped.read(member)
    else:
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tarred:
            extracted = tarred.extractfile(member)
            if extracted is None:
                msg = f"{member} is not a file of {name}"
                raise RuntimeError(msg)
            executable = extracted.read()
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".partial")
    partial.write_bytes(executable)
    partial.chmod(0o755)
    partial.replace(path)


def install(root: Path) -> Path:
    """Download, check and install this machine's server under `root`, once."""
    path = installed_path(root)
    if path.is_file():
        return path
    release = host()
    if release not in SHA256:
        msg = f"Temporal's Java SDK releases no test server for {release}"
        raise RuntimeError(msg)
    with urllib.request.urlopen(f"{RELEASE_URL}/{asset(release)}", timeout=DOWNLOAD_TIMEOUT_S) as response:  # noqa: S310 - https
        archive = response.read()
    unpack(archive, release, path)
    return path


if __name__ == "__main__":
    server = PREINSTALLED if PREINSTALLED.is_file() else install(Path(sys.argv[1]))
    sys.stdout.write(f"Temporal test server {VERSION}: {server}\n")
