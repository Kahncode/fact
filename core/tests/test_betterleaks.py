import hashlib
import io
import re
import tarfile
from pathlib import Path

import pytest
from fact.core import betterleaks

PLATFORM = "linux_x64"  # asked for on any host, as for a sandbox


def _release(folder: Path) -> bytes:
    """Write a stand-in release archive holding a `betterleaks` executable, written where the release URL points."""
    content = b"#!/bin/sh\necho betterleaks\n"
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tarred:
        member = tarfile.TarInfo("betterleaks")
        member.size = len(content)
        tarred.addfile(member, io.BytesIO(content))
    archive = buffer.getvalue()
    (folder / f"betterleaks_{betterleaks.VERSION}_{PLATFORM}.tar.gz").write_bytes(archive)
    return archive


@pytest.fixture
def release(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "release"
    folder.mkdir()
    monkeypatch.setattr(betterleaks, "RELEASE_URL", folder.as_uri())
    monkeypatch.setattr(betterleaks, "PREINSTALLED", tmp_path / "no-image")
    return folder


def test_fetched_once_into_the_data_dir_and_reused(
    release: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = _release(release)
    monkeypatch.setitem(betterleaks.SHA256, PLATFORM, hashlib.sha256(archive).hexdigest())
    data_dir = tmp_path / "data"

    path = betterleaks.binary(PLATFORM, data_dir)

    assert path == data_dir / "tools" / "betterleaks" / betterleaks.VERSION / PLATFORM / "betterleaks"
    assert path.read_bytes().startswith(b"#!/bin/sh")
    for leftover in release.iterdir():  # nothing to download any more
        leftover.unlink()
    assert betterleaks.binary(PLATFORM, data_dir) == path


def test_a_checksum_mismatch_raises_and_leaves_no_binary(
    release: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _release(release)
    monkeypatch.setitem(betterleaks.SHA256, PLATFORM, "0" * 64)
    data_dir = tmp_path / "data"

    with pytest.raises(betterleaks.BetterleaksError, match="SHA-256"):
        betterleaks.binary(PLATFORM, data_dir)

    assert not any(path.is_file() for path in data_dir.rglob("*"))


def test_the_image_binary_is_used_when_installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(betterleaks, "PREINSTALLED", tmp_path / "opt")
    installed = betterleaks.install_dir(tmp_path / "opt", PLATFORM) / "betterleaks"
    installed.parent.mkdir(parents=True)
    installed.write_bytes(b"")
    assert betterleaks.binary(PLATFORM, tmp_path / "data") == installed


def test_the_sandbox_image_installs_the_pinned_release() -> None:
    """Fact's sandbox Dockerfile cannot run this module (its folder is the whole build context): it copies the pins."""
    dockerfile = Path(__file__).resolve().parents[2] / ".fact" / "sandboxes" / "python" / "Dockerfile"
    args = dict(re.findall(r"^ARG (BETTERLEAKS_\w+)=(\S+)$", dockerfile.read_text(encoding="utf-8"), re.MULTILINE))
    assert args == {
        "BETTERLEAKS_VERSION": betterleaks.VERSION,
        "BETTERLEAKS_SHA256_LINUX_X64": betterleaks.SHA256["linux_x64"],
        "BETTERLEAKS_SHA256_LINUX_ARM64": betterleaks.SHA256["linux_arm64"],
    }
