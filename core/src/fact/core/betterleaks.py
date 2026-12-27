"""
The pinned betterleaks binary (`docs/spec/secrets.md`, Secrets are scrubbed on write).

`VERSION` and `SHA256` (each release asset fact uses, from the release's `checksums.txt`) are the one place that names
them. `binary(platform, data_dir)` returns the binary for a platform: the one an image installed under `PREINSTALLED`
when it is there, else `<data_dir>/tools/betterleaks/<version>/<platform>/`, downloaded on first use through the shared
downloader (`fact.core.release_download`: retried, its SHA-256 checked before it is extracted, a mismatch raises and
leaves nothing behind), and reused after. A `linux` platform can
be asked for on any host (`linux_platform()`), for the binaries a sandbox needs.

Standard library only: the images run this file alone at build, with `release_download.py` beside it, before the
workspace is installed (`python betterleaks.py /opt/fact/tools`, see `docker/api.Dockerfile`). `scripts/install_tools.py`
installs it for the tests and a developer, whose git hook runs it (`installed`).
"""

import importlib.util
import io
import platform as host
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path
from types import ModuleType


def _downloader() -> ModuleType:
    """`fact.core.release_download`; run alone (an image's build), the file of that name beside this one."""
    if __package__:
        from fact.core import release_download  # noqa: PLC0415 - imported here so the script form can load it by path

        return release_download
    spec = importlib.util.spec_from_file_location("release_download", Path(__file__).with_name("release_download.py"))
    if spec is None or spec.loader is None:
        msg = "betterleaks: release_download.py is not beside betterleaks.py"
        raise ImportError(msg)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


release_download = _downloader()

VERSION = "2.0.3"
SHA256 = {
    "darwin_arm64": "66b4ee570aeb0a8183503c89f39c5f619a526756ddc07ceaf67e7903754b7fce",
    "darwin_x64": "3a6dd8b2ccef0d6afedb5cffa32b5fcdafd19dda249f4df6a7366ab3f3c364a4",
    "linux_arm64": "8790663ed57553f56aa8b750773c745fc900a5bf88055a224317fea37f096927",
    "linux_x64": "08300905d9c526a19712779ba05084a734ed9fdcc633da72a8ec4a708a6ba2ac",
    "windows_arm64": "c53585ba82ebcf6e04a02e9e0fa79b9742038c8d64d0449659c2ab3559aa95be",
    "windows_x64": "16a54819cfa171e42f71ff2814ae88c4bd6d29761b53d2c62b0d0b50f059b2f6",
}
RELEASE_URL = f"https://github.com/betterleaks/betterleaks/releases/download/v{VERSION}"
# Where an image installs the binary at build (the same layout as `<data_dir>/tools`)
PREINSTALLED = Path("/opt/fact/tools")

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
    try:
        archive = release_download.fetch(f"{RELEASE_URL}/{_asset(platform)}", SHA256[platform])
    except release_download.ReleaseDownloadError as exc:
        msg = f"betterleaks: {exc}"
        raise BetterleaksError(msg) from exc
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


def installed() -> Path:
    """Return this machine's binary installed ahead, an image's or `scripts/install_tools.py`'s: never a download."""
    platform = host_platform()
    for root in (PREINSTALLED, release_download.tools_dir()):
        path = install_dir(root, platform) / _executable(platform)
        if path.is_file():
            return path
    msg = f"betterleaks {VERSION} is not installed: run `uv run --no-project python -I scripts/install_tools.py` once"
    raise BetterleaksError(msg)


if __name__ == "__main__":
    # An image's build: `python betterleaks.py <root>` installs this machine's binary under <root> and checks it runs
    executable = install(Path(sys.argv[1]), host_platform())
    subprocess.run([executable, "version"], check=True)  # noqa: S603 (the binary just checked)
