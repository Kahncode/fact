"""`fact runner status`: each pool's pause and runs, as the API last answered the runner's heartbeat."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fact.cli.dev_lock import LOCK_NAME, DevLock
from fact.cli.runner_home_status import status_lines
from fact.core.runner_home import HEARTBEATS_SUBDIR
from fact.core.runner_home_files import Home

NOW = datetime(2026, 12, 30, 3, 0, tzinfo=UTC)
ANSWERED = NOW - timedelta(minutes=20)
UNTIL = NOW + timedelta(hours=1)
RUNS = [
    {"id": "60dde984aaaa", "task": "jess#359", "status": "paused", "stage": None},
    {"id": "9e030db4bbbb", "task": "jess#1336", "status": "running", "stage": "Wait for CI"},
]
RUN_LINES = ["  jess#359   60dde984  paused", "  jess#1336  9e030db4  running: Wait for CI"]


def _local(moment: datetime) -> str:
    return f"{moment.astimezone():%Y-%m-%d %H:%M}"


def _lines(tmp_path: Path, *, ok: bool, until: datetime | None, on_machine: list[str]) -> list[str]:
    """Return the lines of status from the pool's on, for a running runner whose last heartbeat is `ok` or not."""
    home = tmp_path / "home é"
    (home / HEARTBEATS_SUBDIR).mkdir(parents=True)
    (home / "fact.yaml").write_text(
        "runner:\n  pools:\n    - {pool: jess/default, token_env: TOKEN, type: local}\n", encoding="utf-8"
    )
    (home / ".env").write_text("TOKEN=tok\n", encoding="utf-8")
    pause = {"until": until.isoformat() if until else None}
    beat: dict[str, Any] = {
        "sent_at": NOW.isoformat(),
        "ok": ok,
        "refused": None,
        "answer": {"at": ANSWERED.isoformat(), "pools": [{"pool": "jess/default", "pause": pause, "runs": RUNS}]},
        "pools": [{"pool": "jess/default", "runs": on_machine}],
    }
    (home / HEARTBEATS_SUBDIR / "source.json").write_text(json.dumps(beat), encoding="utf-8")
    lock = DevLock(home / LOCK_NAME)
    lock.acquire()
    try:
        lines = status_lines(Home(home), NOW)
    finally:
        lock.release()
    return lines[next(i for i, line in enumerate(lines) if line.startswith("jess/default")) :]


@pytest.mark.parametrize("until", [UNTIL, None])
def test_a_paused_pool_says_until_when_and_each_run_its_state(tmp_path: Path, until: datetime | None) -> None:
    lines = _lines(tmp_path, ok=True, until=until, on_machine=["9e030db4bbbb"])

    end = _local(until) if until else "a person resumes it"
    assert lines == [f"jess/default: connected, local, paused until {end}", *RUN_LINES]


def test_while_the_api_does_not_answer_status_says_so_and_shows_the_last_states_with_their_time(
    tmp_path: Path,
) -> None:
    lines = _lines(tmp_path, ok=False, until=UNTIL, on_machine=["9e030db4bbbb", "c1a1med0cccc"])

    assert "the API does not answer" in lines[0]
    assert lines[0].endswith(f"paused until {_local(UNTIL)}")
    assert _local(ANSWERED) in lines[1]
    assert lines[2:4] == RUN_LINES
    assert "c1a1med0" in lines[4]  # claimed since: on the machine, with no state yet
