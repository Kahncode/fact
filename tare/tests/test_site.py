"""`tare build-site`: the page's series of days, and a site that is the same from the same data."""

import json
from datetime import date
from pathlib import Path
from typing import Any

from tare import store
from tare.cli import main
from tare.site.build import STATIC, build
from tare.site.series import point


def record(day: str, *, app: int, test: int) -> dict[str, Any]:
    """A day's record with what the page reads; the Python plugin's metrics present."""
    category = {"app": {"code": app, "comment": 10}, "test": {"code": test, "comment": 0}, "docs": {"code": 5}}
    summary = {"avg": 2.5, "p95": 6, "max": 9, "distribution": {"1-5": 3, ">50": 1}}
    return {
        "schema": 1,
        "date": day,
        "commit": {"sha": "a" * 40, "date": f"{day}T10:00:00+00:00"},
        "tare": "0.1.0",
        "tools": {"scc": "4.1.0"},
        "layout": {"languages": {"Python": {"files": 3}}, "modules": {".": {"files": 3}}, "tests": {"files": 1}},
        "lines": {"by_category": category, "by_module": {".": {"code": app + test}}, "file_size": summary},
        "functions": {"functions": 4, "length": summary, "cyclomatic": summary},
        "duplication": {"percentage": 1.5, "duplicated_lines": 3},
        "markdown": {"lines": 40, "agent_instructions": {"tokens": 120}},
        "plugins": {"python": {"cognitive_complexity": summary, "suppressions": {"noqa": 2, "type_ignore": 1}}},
        "git": {"commits": 2, "added": 30, "removed": 10, "net": 20},
    }


def test_a_day_holds_the_numbers_of_each_section() -> None:
    found = point(record("2026-01-01", app=90, test=45))

    assert found["growth"] == {
        "app": 90,
        "test": 45,
        "docs": 5,
        "generated": 0,
        "test_ratio": 0.5,
        "modules": {".": 135},
    }
    assert found["slop"]["comment_share"] == 6.9  # 10 comment lines of 145
    assert found["slop"]["churn"] == 40
    assert found["slop"]["suppressions"] == {"noqa": 2, "type_ignore": 1}
    assert found["structure"]["cognitive"] == {"avg": 2.5, "p95": 6, "max": 9}
    assert found["structure"]["file_size_distribution"] == {"1-5": 3, ">50": 1}
    assert found["layout"]["languages"] == {"Python": 3}


def test_a_day_holds_its_matured_rework_windows_for_the_series_and_tables() -> None:
    fate = {"added": 10, "survived": 6, "moved": 1, "reworked": 3}
    window = {"end": "b" * 40, **fate, "modules": {"api": fate}, "files": {"api/app.py": fate}}

    found = point({"date": "2026-01-01", "rework": {"30": window, "14": window}})

    assert list(found["rework"]) == ["14", "30"]
    assert found["rework"]["14"] == {
        **fate,
        "modules": {"api": {"added": 10, "reworked": 3}},
        "files": {"api/app.py": 3},
    }
    assert point({"date": "2026-01-02"})["rework"] == {}


def test_a_metric_a_day_does_not_hold_is_none_not_zero() -> None:
    found = point({"date": "2026-01-01", "lines": {"by_category": {"app": {"code": 0}}}})

    assert found["growth"]["test_ratio"] is None
    assert found["slop"]["suppressions"] is None
    assert found["slop"]["churn"] is None
    assert found["structure"]["cognitive"] is None
    assert found["structure"]["file_size_distribution"] is None


def test_the_site_holds_every_day_in_order_and_is_the_same_when_built_again(tmp_path: Path) -> None:
    data = tmp_path / "data"
    store.write(data, date(2026, 1, 2), record("2026-01-02", app=100, test=50))
    store.write(data, date(2026, 1, 1), record("2026-01-01", app=90, test=45))

    first = _files(build(data, tmp_path / "site", "owner/<repo>"))
    again = _files(build(data, tmp_path / "again", "owner/<repo>"))

    assert set(first) == {*STATIC, "data.json"}
    assert first == again
    payload = json.loads(first["data.json"])
    assert [day["date"] for day in payload["days"]] == ["2026-01-01", "2026-01-02"]
    assert b"<h1>owner/&lt;repo&gt;</h1>" in first["index.html"]
    assert b'id="rework-tables"' in first["index.html"]


def test_the_command_titles_the_page_and_refuses_a_missing_data_folder(tmp_path: Path) -> None:
    data = tmp_path / "data"
    store.write(data, date(2026, 1, 1), record("2026-01-01", app=1, test=1))
    out = tmp_path / "site"

    assert main(["build-site", "--data", str(data), "--out", str(out), "--title", "acme/app"]) == 0
    assert json.loads((out / "data.json").read_text(encoding="utf-8"))["title"] == "acme/app"
    assert main(["build-site", "--data", str(tmp_path / "absent"), "--out", str(out)]) == 1


def _files(folder: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted(folder.iterdir())}
