"""
The pinned Temporal time-skipping test server (`temporal_server.start_time_skipping`), installed ahead of the tests.

`uv run --no-project python -I scripts/install_tools.py` puts it at `~/.fact/tools/temporal-test-server/<version>/`,
downloaded by the shared downloader (`fact.core.release_download`), its SHA-256 checked before it is extracted; once
there, it is reused. CI's install step (`.github/actions/tools`) and `scripts/setup.py` run it, so a test never
downloads it, nor lets temporalio download one. fact's sandbox image holds the same version already
(`.fact/sandboxes/python/Dockerfile`, which `testing/test_temporal_server.py` checks). It is a native binary of Temporal's
Java SDK, released with it. Standard library only, as it runs before the workspace is installed.
"""

import io
import platform
import tarfile
import zipfile
from pathlib import Path

from fact.core.release_download import fetch, write_executable

VERSION = "1.42.0"
# each release archive's, from the release's `SHA256SUMS`
SHA256 = {
    "linux_amd64": "ccef8814fe9207483ffd21db3588455f85f5cbf47b53c43e66e87d7afd0fd334",
    "linux_arm64": "59394bb97827df1f34be0a12000ddc76e20ac9c1a8a494a6999a4369047985ab",
    "macOS_amd64": "9082a2f4da7321bd75ae549b724fab2306ce53ac38ab2c5b9802d355a8dbe86e",
    "macOS_arm64": "73d4fb53b41ea93a999caf5f9bbc7ebc7b349c94c0bfe13a60e2497344ed639a",
    "windows_amd64": "1787975f03a37e869cc107cf6d4171563fc693df9b6b424f9be73a3e101f8232",
}
PREINSTALLED = Path("/opt/temporal/temporal-test-server")  # fact's sandbox image's: nothing to install there
RELEASE_URL = f"https://github.com/temporalio/sdk-java/releases/download/v{VERSION}"
SYSTEMS = {"Linux": "linux", "Darwin": "macOS", "Windows": "windows"}
ARCHES = {"x86_64": "amd64", "amd64": "amd64", "arm64": "arm64", "aarch64": "arm64"}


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
    """Write the server of `release`'s `archive` (its SHA-256 checked by `fetch`) to `path`, whole or not at all."""
    name = asset(release)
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
    write_executable(path, executable)


def install(root: Path) -> Path:
    """Download, check and install this machine's server under `root`, once."""
    path = installed_path(root)
    if path.is_file():
        return path
    release = host()
    if release not in SHA256:
        msg = f"Temporal's Java SDK releases no test server for {release}"
        raise RuntimeError(msg)
    archive = fetch(f"{RELEASE_URL}/{asset(release)}", SHA256[release])
    unpack(archive, release, path)
    return path
