"""`scripts/update_temporal_tools.py` writes a new version and its release's checksums into the pin and the image."""

import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import update_temporal_tools as updater  # noqa: E402


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    for name in (updater.DOCKERFILE, *(tool.pin for tool in updater.TOOLS)):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, tmp_path / name)
    return tmp_path


@pytest.mark.parametrize("tool", updater.TOOLS, ids=lambda tool: tool.name)
def test_a_new_version_is_pinned_with_its_releases_checksums(checkout: Path, tool: updater.Tool) -> None:
    new = {asset.replace(tool.version, "99.0.0"): f"{n:064x}" for n, asset in enumerate(tool.assets.values())}
    asked: list[str] = []

    def get(url: str) -> bytes:
        asked.append(url)
        return "".join(f"{sha}  ./{asset}\n" for asset, sha in new.items()).encode()

    updater.update(checkout, tool, "99.0.0", get)

    assert "/v99.0.0/" in asked[0]
    pin = (checkout / tool.pin).read_text(encoding="utf-8")
    assert 'VERSION = "99.0.0"\n' in pin
    assert all(sha in pin for sha in new.values())
    assert not any(sha in pin for sha in tool.assets)
    assert f"ARG {tool.image_arg}=99.0.0\n" in (checkout / updater.DOCKERFILE).read_text(encoding="utf-8")


def test_a_release_without_one_of_the_archives_changes_nothing(checkout: Path) -> None:
    tool = updater.TOOLS[0]
    before = (checkout / tool.pin).read_bytes()
    with pytest.raises(KeyError):
        updater.update(checkout, tool, "99.0.0", lambda _url: b"")
    assert (checkout / tool.pin).read_bytes() == before
