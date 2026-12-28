"""The usage windows `fact-harness codex` reports, from session files recorded with codex-cli 0.180.0."""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fact.core.harness_protocol import HarnessRequest, HarnessResult
from fact.harness.codex.adapter import run_codex
from fact.harness.codex.usage_windows import rollout_windows
from fact.harness.protocol_io import Events

FIXTURES = Path(__file__).parent / "fixtures"
FAKE = [sys.executable, str(FIXTURES / "fake_codex.py")]
FIVE_HOUR = FIXTURES / "codex_rollout_five_hour.jsonl"
RESET = 1798077836  # its five-hour window's


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("FAKE_STREAM", str(FIXTURES / "codex_stream_ok.jsonl"))
    monkeypatch.setenv("FAKE_ROLLOUT", str(FIVE_HOUR))
    monkeypatch.delenv("CODEX_API_KEY", raising=False)
    home = tmp_path / "wörk space" / ".codex-home"
    home.mkdir(parents=True)
    return home.parent


def _sign_in(workspace: Path) -> None:
    (workspace / ".codex-home" / "auth.json").write_text("{}", encoding="utf-8")


async def _session(workspace: Path, **request: str) -> HarnessResult:
    events = Events((workspace.parent / "events.jsonl").open("a", encoding="utf-8", newline="\n"))
    try:
        return await run_codex(HarnessRequest(prompt="go", isolation="container", **request), events, FAKE, workspace)
    finally:
        events.close()


async def test_a_subscriptions_session_reports_its_own_windows_a_resume_not_the_earlier_ones(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sign_in(workspace)
    first = await _session(workspace)
    assert [(w.name, w.utilization) for w in first.usage_windows.codex.windows] == [
        ("five_hour", 0.92),
        ("weekly", 0.40),
    ]
    assert first.usage_windows.codex.windows[0].resets_at == datetime.fromtimestamp(RESET, UTC)

    monkeypatch.delenv("FAKE_ROLLOUT")
    assert first.session_id is not None
    resumed = await _session(workspace, resume_session_id=first.session_id)
    assert (resumed.session_id, resumed.usage_windows.seen) == (first.session_id, False)


async def test_a_session_an_api_key_signs_in_reports_no_window(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODEX_API_KEY", "sk-fake")
    result = await _session(workspace)
    assert (result.end, result.usage_windows.seen) == ("no_answer", False)


async def test_a_refused_sessions_reset_is_its_used_up_windows(
    workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sign_in(workspace)
    used_up = tmp_path / "used_up.jsonl"
    used_up.write_text(FIVE_HOUR.read_text(encoding="utf-8").replace("92.0", "100.0"), encoding="utf-8")
    monkeypatch.setenv("FAKE_ROLLOUT", str(used_up))
    monkeypatch.setenv("FAKE_STREAM", str(FIXTURES / "codex_stream_usage_limit.jsonl"))
    result = await _session(workspace)
    assert (result.end, result.limit_resets_at) == ("rate_limited", datetime.fromtimestamp(RESET, UTC))


def _window(minutes: int | None, resets_at: int | None = RESET) -> dict[str, float | None]:
    return {"used_percent": 50.0, "window_minutes": minutes, "resets_at": resets_at}


@pytest.mark.parametrize(
    ("limits", "names"),
    [
        ({"limit_id": "codex", "primary": _window(10080), "secondary": None}, ["weekly"]),
        ({"limit_id": None, "primary": _window(299), "secondary": _window(10079)}, ["five_hour", "weekly"]),
        ({"limit_id": "codex_other", "primary": _window(10080)}, ["codex_other weekly"]),
        ({"limit_id": "spark", "primary": _window(300)}, ["spark five_hour"]),
        ({"limit_id": "codex", "primary": _window(43200)}, ["monthly"]),  # a free plan's only one
        ({"limit_id": "codex", "primary": _window(60)}, ["60m"]),
        ({"limit_id": "codex", "primary": _window(None), "secondary": _window(300, None)}, []),
        ({"limit_id": "codex", "primary": None, "secondary": None}, []),
        (None, []),
    ],
)
def test_a_window_is_named_by_its_limit_and_length_and_one_incomplete_is_skipped(
    tmp_path: Path, limits: dict | None, names: list[str]
) -> None:
    path = tmp_path / "rollout.jsonl"
    record = {"type": "event_msg", "payload": {"type": "token_count", "info": None, "rate_limits": limits}}
    path.write_text("not json\n" + json.dumps(record) + "\n", encoding="utf-8")
    assert [w.name for w in rollout_windows(path).windows] == names
