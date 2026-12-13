"""`python -m fact.api.sync` checks in to Sentry's `sync` monitor at a pass's start and end."""

from typing import Any

import pytest
from fact.api.sync import __main__ as sync_main
from fact.api.sync.run import SyncReport
from fact.core.settings import Settings
from sentry_stub import reporting


@pytest.mark.usefixtures("settings")
@pytest.mark.parametrize(("fails", "end"), [(False, "ok"), (True, "error")])
async def test_a_pass_checks_in_progress_then_its_end(
    monkeypatch: pytest.MonkeyPatch, *, fails: bool, end: str
) -> None:
    async def one_pass(_settings: Settings, _max_seconds: float | None, _log: Any) -> SyncReport:  # noqa: ANN401
        if fails:
            raise RuntimeError
        return SyncReport()

    monkeypatch.setattr(sync_main, "one_pass", one_pass)
    monkeypatch.setattr(sync_main, "report_errors", lambda _settings: True)  # the stub below reports
    with reporting() as sent:
        if fails:
            with pytest.raises(RuntimeError):
                await sync_main.run(1)
        else:
            assert await sync_main.run(1) == 0

    assert [(c["monitor_slug"], c["status"]) for c in sent.check_ins] == [("sync", "in_progress"), ("sync", end)]
