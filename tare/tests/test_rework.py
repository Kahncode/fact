"""Rework: what became of a day's added lines 14 and 30 days later, written once each window has matured."""

from datetime import date
from pathlib import Path
from typing import Any

from repos import commit, init

from tare import store
from tare.backfill import collect
from tare.config import Config

KEPT = "def kept():\n    return 'this line stays exactly as it was written'\n"
MOVED = (
    "def relocated_helper(first_argument, second_argument):\n"
    "    combined_value = first_argument + second_argument * 2\n"
    "    return combined_value - first_argument // 3\n"
)
REWRITTEN = "def rewritten():\n    return 'the first attempt at this function'\n"


def measure(_tree: Path, config: Config) -> dict[str, Any]:
    return {"layout": {"config": config.as_dict(), "modules": {".": {"files": 1}}}}


def _collect(root: Path, data: Path, until: date) -> None:
    collect(root, data, Config(), until=until, measure=measure, versions=dict)


def test_a_days_lines_survive_move_or_are_reworked_once_the_window_matured(tmp_path: Path) -> None:
    root = init(tmp_path / "repo")
    commit(root, "2026-01-01T10:00:00", {"app.py": KEPT + MOVED + REWRITTEN, "uv.lock": "x\n", "NOTES.md": "n\n"})
    # four days later: one function rewritten, another moved unchanged to another file
    commit(root, "2026-01-05T10:00:00", {
        "app.py": KEPT + "def rewritten():\n    return 'a second, different attempt'\n",
        "helpers.py": MOVED,
    })  # fmt: skip
    data = tmp_path / "data"

    _collect(root, data, date(2026, 1, 14))

    assert "rework" not in store.read(data, date(2026, 1, 1))

    _collect(root, data, date(2026, 1, 15))

    windows = store.read(data, date(2026, 1, 1))["rework"]
    assert set(windows) == {"14"}
    fate = {key: windows["14"][key] for key in ("added", "survived", "moved", "reworked")}
    # the lockfile and the markdown count no line; the rewritten function's body line is reworked
    assert fate == {"added": 7, "survived": 3, "moved": 3, "reworked": 1}
    assert windows["14"]["modules"] == {".": fate}
    assert windows["14"]["files"] == {"app.py": fate}

    _collect(root, data, date(2026, 1, 31))

    windows = store.read(data, date(2026, 1, 1))["rework"]
    assert set(windows) == {"14", "30"}
    assert windows["30"]["reworked"] == 1
