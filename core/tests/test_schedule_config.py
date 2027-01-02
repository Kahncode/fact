"""Schedule files: loading `.fact/schedules/<name>.yaml` and the next fire time of their cron."""

from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fact.core.config_files import ConfigError, load_config_file
from fact.core.schedule_config import ScheduleConfig, next_fire, schedule_files


def _write(home: Path, name: str, text: str) -> None:
    folder = home / ".fact" / "schedules"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8")


def test_a_file_loads_with_the_defaults(tmp_path: Path) -> None:
    _write(tmp_path, "weekly_deps.yaml", "title: Update deps\ncron: '0 6 * * 1'\nworkflow: standard\nprompt: deps\n")
    _write(tmp_path, "notes.md", "not a schedule")

    (path,) = schedule_files(tmp_path / ".fact")

    assert path.name == "weekly_deps.yaml"
    assert load_config_file(path, ScheduleConfig) == ScheduleConfig(
        title="Update deps",
        cron="0 6 * * 1",
        workflow="standard",
        prompt="deps",
        priority="high",
        type="chore",
        complexity="standard",
    )


def test_no_schedules_folder_is_no_schedule(tmp_path: Path) -> None:
    assert schedule_files(tmp_path / ".fact") == []


@pytest.mark.parametrize(
    ("fields", "found"),
    [
        ("cron: '0 6 * *'\nbody: x\n", "must have 5 fields"),
        ("cron: '0 0 6 * * 1'\nbody: x\n", "must have 5 fields"),
        ("cron: '61 6 * * 1'\nbody: x\n", "not a valid cron expression"),
        ("cron: '0 6 * * 1'\nprompt: deps\nbody: x\n", "exactly one of prompt"),
        ("cron: '0 6 * * 1'\n", "exactly one of prompt"),
        ("cron: '0 6 * * 1'\nbody: x\ntimezone: Europe/Paris\n", "timezone"),
    ],
)
def test_a_bad_file_names_itself_and_the_reason(tmp_path: Path, fields: str, found: str) -> None:
    _write(tmp_path, "x.yaml", f"title: X\nworkflow: standard\n{fields}")

    (path,) = schedule_files(tmp_path / ".fact")
    with pytest.raises(ConfigError, match=r"x\.yaml") as exc:
        load_config_file(path, ScheduleConfig)
    assert found in str(exc.value)


def test_the_next_fire_is_the_following_monday_at_six_utc() -> None:
    wednesday = datetime(2026, 12, 2, 15, 30, tzinfo=UTC)
    assert next_fire("0 6 * * 1", wednesday) == datetime(2026, 12, 7, 6, 0, tzinfo=UTC)


def test_the_next_fire_is_strictly_after_and_in_utc() -> None:
    monday_six_in_paris = datetime(2026, 12, 7, 7, 0, tzinfo=timezone(timedelta(hours=1)))  # 06:00 UTC
    assert next_fire("0 6 * * 1", monday_six_in_paris) == datetime(2026, 12, 14, 6, 0, tzinfo=UTC)
