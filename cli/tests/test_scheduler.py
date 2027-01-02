"""`fact scheduler on|off|status|run-next` against a mocked API."""

import httpx
import pytest
from fact.cli import api_client
from fact.cli.main import app
from fact.core.settings import Settings, reset_settings
from typer.testing import CliRunner

STATE = {"switch": True, "on": True}
STARTED = {
    "run_id": "r1",
    "workflow_id": "run-gh-Kahncode-fact-12-1",
    "workflow_type": "standard",
    "project": "fact",
}
RUN_NEXT = [
    {"project": "fact", "started": [STARTED], "skipped": [{"task_key": "gh:Kahncode/fact#9", "reason": "is closed"}]},
    {"project": "other", "started": [], "skipped": [], "reason": "max_concurrent_runs 2 reached"},
]


def _task(task_id: str, priority: str = "medium") -> dict[str, object]:
    key = f"gh:Kahncode/fact#{task_id}"
    return {
        "project": "fact",
        "task_key": key,
        "task_id": task_id,
        "priority": priority,
    }


PAUSED = "pool docker is paused until 2026-11-26 18:01 UTC by runner desk: five_hour 91% (reserve 10%) resets 2026-11-26 18:00 UTC"
REQUEST = {"run_id": "r1", "project": "fact", "task_key": "gh:Kahncode/fact#7", "asked_at": "2026-11-26T17:00:00Z"}
PREVIEW = {
    "requests": [{"request": REQUEST, "hold": None, "detail": "", "pool": "fact/docker"}],
    "background": [
        {
            "project": "fact",
            "run": {"task_key": "fact:fact/scorer-judge", "trigger": "score"},
            "before": "gh:Kahncode/fact#15",
            "hold": None,
            "detail": "",
            "pool": "fact/docker",
        }
    ],
    "tasks": [
        {
            "task": _task("12", "low"),
            "hold": "pool_paused",
            "detail": PAUSED,
        },
        {
            "task": _task("13"),
            "hold": "failure_cap",
            "detail": "3 failed runs in a row: start it with Run now on the project's Tasks page",
        },
        {"task": _task("14"), "hold": "dependency", "detail": "waits on gh:Kahncode/fact#12"},
        {"task": _task("15"), "hold": None, "detail": "", "pool": "fact/local"},
    ],
    "pools": [
        {
            "pool": "fact/docker",
            "pool_type": "docker",
            "priority": 10,
            "project": "fact",
            "max_concurrent_runs": 3,
            "active": 4,
            "slots": 2,
            "runners": [
                {
                    "machine_id": "desk",
                    "slots": 2,
                    "free": 0,
                    "last_seen": "2026-11-26T17:30:00Z",
                }
            ],
            "hold": "",
            "pause": {
                "pool": "fact/docker",
                "paused_until": "2026-11-26T18:01:30Z",
                "reason": "five_hour 91% (reserve 10%) resets 2026-11-26 18:00 UTC",
                "set_by": "runner desk",
                "set_at": "2026-11-26T17:20:00Z",
            },
        },
        {
            "pool": "fact/local",
            "pool_type": "local",
            "priority": 0,
            "project": "fact",
            "max_concurrent_runs": None,
            "active": 0,
            "slots": 0,
            "runners": [],
            "hold": "no runner of pool local is connected",
        },
    ],
    "projects": [
        {"project": "fact", "active": 1},
        {"project": "other", "active": 1},
    ],
}


def _use(monkeypatch: pytest.MonkeyPatch, settings: Settings, status: int = 200) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if status != 200:  # noqa: PLR2004
            return httpx.Response(status, json={"detail": "Not Found"})
        if request.url.path.endswith("/preview"):
            return httpx.Response(200, json=PREVIEW)
        if request.url.path.endswith("/run-next"):
            return httpx.Response(200, json=RUN_NEXT)
        return httpx.Response(200, json={**STATE, "on": not request.url.path.endswith("/off")})

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(api_client, "make_client", lambda: httpx.Client(base_url=settings.api_url, transport=transport))


@pytest.mark.parametrize(
    ("command", "shown"),
    [("on", "Scheduler: on"), ("off", "Scheduler: off"), ("status", "Scheduler: on")],
)
def test_scheduler_commands(settings: Settings, monkeypatch: pytest.MonkeyPatch, command: str, shown: str) -> None:
    _use(monkeypatch, settings)  # `on` and `off` only show the state the API answers with
    result = CliRunner().invoke(app, ["scheduler", command])
    assert result.exit_code == 0, result.output
    assert shown in result.output


def test_run_next_says_what_each_project_started_or_why_not(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use(monkeypatch, settings)
    monkeypatch.setenv("FACT_UI__URL", "http://fact.test")
    reset_settings()
    result = CliRunner().invoke(app, ["scheduler", "run-next"])
    assert result.exit_code == 0, result.output
    assert "fact: started run-gh-Kahncode-fact-12-1 (http://fact.test/projects/fact/runs/r1)" in result.output
    assert "fact: skipped gh:Kahncode/fact#9: is closed" in result.output
    assert "other: nothing started: max_concurrent_runs 2 reached" in result.output


def test_status_previews_what_start_next_would_do(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    _use(monkeypatch, settings)
    result = CliRunner().invoke(app, ["scheduler", "status"])
    assert result.exit_code == 0, result.output
    out = result.output
    pool_line = next(line for line in out.splitlines() if line.startswith("Pool:"))
    runner_line = next(line for line in out.splitlines() if line.strip().startswith("runner desk"))
    assert all(shown in runner_line for shown in ("0 of 2 slots free", "17:30"))
    pause_line = next(line for line in out.splitlines() if "paused until" in line)
    assert all(shown in pause_line for shown in ("2026-11-26 18:01 UTC", "runner desk", "five_hour 91%"))
    assert "no new run: no runner of pool local is connected" in out  # why a pool with none takes nothing
    assert all(shown in pool_line for shown in ("fact/docker", "priority 10", "2 slots held of max 3", "4 active"))
    uncapped_line = next(line for line in out.splitlines() if line.startswith("Pool:") and "fact/local" in line)
    assert "0 slots held, no limit, 0 active" in uncapped_line
    assert out.index("gh:Kahncode/fact#7") < out.index("gh:Kahncode/fact#12")  # a run asking for a slot goes first
    assert "gets the next slot, on fact/docker" in out
    assert "starts next, on fact/local" in out  # the pool a run would get
    assert out.index("#14") < out.index("fact:fact/scorer-judge") < out.index("#15")  # before the task it precedes
    lines = [line for line in out.splitlines() if "gh:Kahncode/fact#" in line and "waits" in line]
    assert ["#12" in lines[0], "#13" in lines[1], "#14" in lines[2]] == [True, True, True]  # start order
    assert "failure_cap" in lines[1]
    assert "low" in lines[0]
    assert "medium" in lines[1]
    assert "eff." not in lines[1]


def test_no_switch_outside_dev_is_an_error(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    _use(monkeypatch, settings, status=404)
    result = CliRunner().invoke(app, ["scheduler", "off"])
    assert result.exit_code == 1
    assert "404" in result.output
