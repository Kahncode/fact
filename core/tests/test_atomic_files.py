import stat
import sys
from pathlib import Path

import pytest
from fact.core.atomic_files import write_whole

OWNER_ONLY = 0o600


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no POSIX file modes")
def test_a_private_file_is_its_owners_only_before_its_content_is_in_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "live" / "record.json"
    before: list[tuple[int, int]] = []
    write_text = Path.write_text

    def observed(self: Path, data: str, encoding: str | None = None) -> int:
        found = self.stat()
        before.append((stat.S_IMODE(found.st_mode), found.st_size))
        return write_text(self, data, encoding=encoding)

    monkeypatch.setattr(Path, "write_text", observed)
    write_whole(path, "token", private=True)

    assert before == [(OWNER_ONLY, 0)]
    assert path.read_text(encoding="utf-8") == "token"
    assert stat.S_IMODE(path.stat().st_mode) == OWNER_ONLY


def test_a_failed_write_leaves_the_old_file_and_no_temporary_one(tmp_path: Path) -> None:
    path = tmp_path / "record.json"
    write_whole(path, b"old\n")

    with pytest.raises(UnicodeEncodeError):
        write_whole(path, "new \ud800")  # no UTF-8 for a lone surrogate: fails once the temporary file is there

    assert path.read_bytes() == b"old\n"
    assert list(tmp_path.iterdir()) == [path]


def test_a_reader_listing_the_folder_never_finds_the_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "record.json"
    listed: list[Path] = []
    replace = Path.replace

    def observed(self: Path, target: Path) -> Path:
        listed.extend(tmp_path.glob("*.json"))
        return replace(self, target)

    monkeypatch.setattr(Path, "replace", observed)
    write_whole(path, "{}")

    assert listed == []
    assert path.is_file()
