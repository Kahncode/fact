"""
The pinned betterleaks binary (`docs/spec/19-cloud.md`, Secrets are scrubbed on write).

`VERSION` and `SHA256` (each release asset fact uses, from the release's `checksums.txt`) are the one place that names
them. `binary(platform, data_dir)` returns the binary for a platform: the one an image installed under `PREINSTALLED`
when it is there, else `<data_dir>/tools/betterleaks/<version>/<platform>/`, downloaded on first use, its SHA-256
checked before it is extracted (a mismatch raises and leaves nothing behind), and reused after. A `linux` platform can
be asked for on any host (`linux_platform()`), for the binaries a sandbox needs.

Standard library only: the images run this file alone at build, before the workspace is installed
(`python betterleaks.py /opt/fact/tools`, see `docker/api.Dockerfile`).
"""

import hashlib
import io
import platform as host
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

VERSION = "1.10.1"
SHA256 = {
    "darwin_arm64": "ca91eb3b006f15478411f235b5e2712fb15cea74f6701ebadc2364efe0af1403",  # pragma: allowlist secret
    "darwin_x64": "1ae2e3885d161918d8ad2e911e205e73f0d9ffba52c85b38126586c52d355ef4",  # pragma: allowlist secret
    "linux_arm64": "62a63199f9f61a6b5e5a6f58f048493db20fbc8c770014f4d903a4d97886e1bf",  # pragma: allowlist secret
    "linux_x64": "c174b42d7aa60caf58c0c3e555c0e4bed01fe6b0d99a412bce777b5af4ce913e",  # pragma: allowlist secret
    "windows_arm64": "f93d26dfc7b939f967c74e3f908b44faec1b1cb6ffb29c75c0a1d7e713ab8f70",  # pragma: allowlist secret
    "windows_x64": "53d4b37635a999992fb8e1d79f8215279315cbb3b4139314289b69407e79143d",  # pragma: allowlist secret
}
RELEASE_URL = f"https://github.com/betterleaks/betterleaks/releases/download/v{VERSION}"
# Where an image installs the binary at build (the same layout as `<data_dir>/tools`)
PREINSTALLED = Path("/opt/fact/tools")
DOWNLOAD_TIMEOUT_S = 120

_ARCHES = {"x86_64": "x64", "amd64": "x64", "arm64": "arm64", "aarch64": "arm64"}
_SYSTEMS = {"linux": "linux", "darwin": "darwin", "windows": "windows"}


class BetterleaksError(RuntimeError):
    """The binary could not be had: an unknown platform, a failed download or a checksum that does not match."""


def _arch() -> str:
    machine = host.machine().lower()
    if machine not in _ARCHES:
        msg = f"betterleaks: no release for the machine {machine!r}"
        raise BetterleaksError(msg)
    return _ARCHES[machine]


def host_platform() -> str:
    """Return this machine's platform, as the release names it: `linux_x64`, `darwin_arm64`, `windows_x64`..."""
    system = host.system().lower()
    if system not in _SYSTEMS:
        msg = f"betterleaks: no release for the system {system!r}"
        raise BetterleaksError(msg)
    return f"{_SYSTEMS[system]}_{_arch()}"


def linux_platform() -> str:
    """Linux on this machine's architecture: what a sandbox container on this host runs."""
    return f"linux_{_arch()}"


def _asset(platform: str) -> str:
    if platform not in SHA256:
        msg = f"betterleaks: unknown platform {platform!r}"
        raise BetterleaksError(msg)
    return f"betterleaks_{VERSION}_{platform}." + ("zip" if platform.startswith("windows") else "tar.gz")


def _executable(platform: str) -> str:
    return "betterleaks.exe" if platform.startswith("windows") else "betterleaks"


def install_dir(root: Path, platform: str) -> Path:
    """`<root>/betterleaks/<version>/<platform>`, `root` being `<data_dir>/tools` or `PREINSTALLED`."""
    return root / "betterleaks" / VERSION / platform


def _download(url: str) -> bytes:
    if not url.startswith(("https://", "file:")):
        msg = f"betterleaks: refusing to download from {url}"
        raise BetterleaksError(msg)
    try:
        with urllib.request.urlopen(url, timeout=DOWNLOAD_TIMEOUT_S) as response:  # noqa: S310 (checked above)
            return response.read()
    except OSError as exc:
        msg = f"betterleaks: downloading {url} failed: {exc}"
        raise BetterleaksError(msg) from exc


def _extract(archive: bytes, platform: str) -> bytes:
    """Return the executable's bytes from the release archive; only that member is read, nothing is written."""
    name = _executable(platform)
    if platform.startswith("windows"):
        with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
            member = next((m for m in zipped.namelist() if m.rsplit("/", 1)[-1] == name), None)
            if member is not None:
                return zipped.read(member)
    else:
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tarred:
            member = next((m for m in tarred.getmembers() if m.isfile() and m.name.rsplit("/", 1)[-1] == name), None)
            if member is not None and (data := tarred.extractfile(member)) is not None:
                return data.read()
    msg = f"betterleaks: {name} is not in the release archive"
    raise BetterleaksError(msg)


def install(root: Path, platform: str) -> Path:
    """Download, check and install the binary under `root` (once: an installed one is returned as it is)."""
    target = install_dir(root, platform)
    path = target / _executable(platform)
    if path.is_file():
        return path
    asset = _asset(platform)
    archive = _download(f"{RELEASE_URL}/{asset}")
    digest = hashlib.sha256(archive).hexdigest()
    if digest != SHA256[platform]:
        msg = f"betterleaks: {asset} has SHA-256 {digest}, not the pinned {SHA256[platform]}"
        raise BetterleaksError(msg)
    executable = _extract(archive, platform)
    # Built aside and renamed into place, so a half-written binary is never found and two processes may race
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{platform}-", dir=target.parent))
    try:
        staged = staging / path.name
        staged.write_bytes(executable)
        staged.chmod(0o755)
        try:
            staging.rename(target)
        except OSError:
            if not path.is_file():  # not another process's install: a real failure
                raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return path


def binary(platform: str, data_dir: Path) -> Path:
    """Return the betterleaks binary for `platform`: the image's when installed, else fetched once under `data_dir`."""
    preinstalled = install_dir(PREINSTALLED, platform) / _executable(platform)
    if preinstalled.is_file():
        return preinstalled
    return install(data_dir / "tools", platform)


if __name__ == "__main__":
    # An image's build: `python betterleaks.py <root>` installs this machine's binary under <root> and checks it runs
    installed = install(Path(sys.argv[1]), host_platform())
    subprocess.run([installed, "version"], check=True)  # noqa: S603 (the binary just checked)
