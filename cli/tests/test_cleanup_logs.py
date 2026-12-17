"""`fact cleanup`'s process logs: those of removed generations and old output go, what a process may write stays."""

import os

import psutil
import pytest
from fact.cli import cleanup_logs
from fact.cli.cleanup_logs import clean_logs
from fact.cli.dev import run_dir
from fact.cli.removal import Report
from fact.core import generations
from fact.core.generations import Generation
from fact.core.process_records import ProcessRecord
from fact.core.settings import Settings

GONE, KEPT = f"1-{'a' * 12}", f"2-{'b' * 12}"
STAYS = {f"worker-{KEPT}-control.log", "temporal.log", "fact-dev.log", "runner-service.log"}
GOES = {f"worker-{GONE}-control.log", f"worker-{GONE}-runner.log.1", f"worker-{GONE}.log", "api.log.1"}


@pytest.mark.parametrize("api_runs", [True, False])
def test_only_the_logs_nothing_uses_go(settings: Settings, monkeypatch: pytest.MonkeyPatch, *, api_runs: bool) -> None:
    monkeypatch.setattr(cleanup_logs, "MAX_LOG_BYTES", 10)
    runs = run_dir(settings)
    generations.write(generations.generations_dir(settings.data_dir), Generation(KEPT, "b" * 40))
    for name in STAYS | GOES:
        (runs.path / name).write_text("short", encoding="utf-8")
    for name in ("api.log", "runner-service.log"):  # over the limit; the second is not `fact dev`'s
        (runs.path / name).write_text("over the limit", encoding="utf-8")
    if api_runs:
        me = psutil.Process()
        runs.write("api", ProcessRecord("api", "source", os.getpid(), me.create_time(), None, []))

    clean_logs(settings, runs, Report(dry_run=False, echo=lambda _line: None))

    assert {p.name for p in runs.path.glob("*.log*")} == STAYS | ({"api.log"} if api_runs else set())
