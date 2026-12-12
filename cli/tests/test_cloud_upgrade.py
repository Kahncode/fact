"""The control worker stops the runs older versions keep waiting, and those past the drain limit, then restarts them."""

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fact.cli import api_client
from fact.cli.cloud_upgrade import REASON, CloudUpgrade
from fact.cli.generations import Generations
from fact.cli.upgrade_api import HttpUpgradeApi, OpenRun, Restart, UpgradeApiError, UpgradeRun, UpgradeRuns
from fact.core.enums import RunOutcome, RunStatus
from fact.core.settings import Settings
from fact.core.settings_sections import UpgradeSettings
from follow_fakes import NEW, NEWER, OLD, Clock, make_workers, prepare, started

T0 = datetime(2026, 12, 1, 12, tzinfo=UTC)  # when OLD stopped being current
DRAIN, STOP = timedelta(minutes=30), timedelta(minutes=5)
POLL = 60.0


@dataclass
class FakeRun:
    run: OpenRun
    sha: str
    status: str = RunStatus.RUNNING
    outcome: str | None = None
    long_wait: bool = False


class FakeApi:
    """The API as the cloud upgrade sees it: runs on versions, its records, stop, terminate and start."""

    def __init__(self) -> None:
        self.sha, self.now, self.down = NEW, T0, False
        self.superseded: dict[str, datetime] = {OLD: T0}
        self.runs: dict[str, FakeRun] = {}
        self.restarts: dict[str, Restart] = {}
        self.done: dict[str, str | None] = {}
        self.stopping: list[str] = []
        self.forced: list[str] = []
        self.started: list[str] = []
        self.no_handoff: list[str] = []  # the tasks started without a handoff note
        self.failing: dict[str, UpgradeApiError] = {}  # by task: the start raises it

    def add(self, run_id: str, sha: str = OLD, **state: object) -> FakeRun:
        self.runs[run_id] = FakeRun(OpenRun(run_id, f"gh:o/acme#{run_id}", "acme"), sha, **state)  # type: ignore[arg-type]
        return self.runs[run_id]

    def upgrade_runs(self) -> UpgradeRuns:
        if self.down:
            msg = "cannot reach the API"
            raise UpgradeApiError(msg)
        found = [
            UpgradeRun(
                r.run, r.status, r.outcome, r.sha[:12], self.superseded.get(r.sha), r.long_wait, self.restarts.get(i)
            )
            for i, r in self.runs.items()
            if (r.sha != self.sha and r.status != RunStatus.FINISHED) or (i in self.restarts and i not in self.done)
        ]
        return UpgradeRuns(self.now, self.sha, found)

    def record_restart(self, run_id: str, cause: str) -> None:
        self.restarts.setdefault(run_id, Restart(cause, self.now, None))

    def update_restart(self, run_id: str, *, forced: bool = False, done: bool = False, note: str | None = None) -> None:
        if forced:
            self.restarts[run_id] = replace(self.restarts[run_id], forced_at=self.now)
        if done:
            self.done[run_id] = note

    def stop(self, run_id: str, reason: str, *, force: bool = False) -> None:
        assert reason == REASON
        if force:  # the API terminates it and records it `stopped` at once
            self.forced.append(run_id)
            self.runs[run_id].status, self.runs[run_id].outcome = RunStatus.FINISHED, RunOutcome.STOPPED
        else:
            self.stopping.append(run_id)

    def finish(self, run_id: str, outcome: str = RunOutcome.STOPPED) -> None:
        self.runs[run_id].status, self.runs[run_id].outcome = RunStatus.FINISHED, outcome

    def start(self, task_key: str, project: str, *, handoff: bool = True) -> str | None:
        assert project == "acme"
        if task_key in self.failing:
            raise self.failing[task_key]
        self.started.append(task_key)
        if not handoff:
            self.no_handoff.append(task_key)
        return None


class Factory:
    """The control worker's cloud upgrade, polled as its supervisor does; `restart` is a control worker restarted."""

    def __init__(self, settings: Settings, workers: Generations, api: FakeApi) -> None:
        self.settings, self.workers, self.api, self.clock = settings, workers, api, Clock()
        self.restart()

    def restart(self) -> None:
        self.upgrade = CloudUpgrade(self.settings, workers=self.workers, log=print, api=self.api, clock=self.clock)

    def check(self, *, after: timedelta = timedelta(0)) -> None:
        """Move the API's clock on by `after`, then run one check."""
        self.api.now += after
        self.clock.now += POLL
        assert self.upgrade() is None  # it never changes a worker


@pytest.fixture
def limits(settings: Settings) -> Settings:
    upgrade = UpgradeSettings(drain_limit=DRAIN, stop_limit=STOP, poll_seconds=POLL)
    return settings.model_copy(update={"upgrade": upgrade})


@pytest.fixture
def workers(limits: Settings, tmp_path: Path) -> Generations:
    """OLD's generation, then NEW's (the API's), through its start."""
    manager = make_workers(limits, tmp_path / "run")
    manager.add(prepare(limits, NEW))
    started(manager, {"acme": "c" * 40})
    return manager


@pytest.fixture
def api() -> FakeApi:
    return FakeApi()


@pytest.fixture
def factory(limits: Settings, workers: Generations, api: FakeApi) -> Factory:
    return Factory(limits, workers, api)


def test_a_run_waiting_for_review_on_the_old_version_starts_again_on_the_new_one(
    factory: Factory, api: FakeApi
) -> None:
    api.add("review", status=RunStatus.WAITING, long_wait=True)
    factory.check()
    assert api.stopping == ["review"]  # gracefully, on its own version: it writes its handoff note
    assert api.restarts["review"].cause == "long_wait"

    factory.check()
    assert api.started == []  # not stopped yet

    api.finish("review")
    factory.check()
    assert api.started == ["gh:o/acme#review"]  # a manual start: its branch, its PR and its handoff note
    assert api.done == {"review": None}
    factory.check()
    assert (api.started, api.stopping, api.forced) == (["gh:o/acme#review"], ["review"], [])


def test_nothing_is_stopped_before_the_new_version_is_served_here(
    limits: Settings, tmp_path: Path, api: FakeApi
) -> None:
    workers = make_workers(limits, tmp_path / "run")
    workers.add(prepare(limits, NEW))  # recorded, not through its start yet
    factory = Factory(limits, workers, api)
    api.add("review", status=RunStatus.WAITING, long_wait=True)

    factory.check()

    assert api.stopping == []


def test_a_run_computing_or_waiting_for_ci_finishes_on_the_old_version(factory: Factory, api: FakeApi) -> None:
    api.add("computing")
    api.add("ci", status=RunStatus.WAITING)  # waiting for CI keeps its slot: not a long wait
    factory.check(after=DRAIN / 2)
    api.finish("computing", RunOutcome.SUCCEEDED)
    api.finish("ci", RunOutcome.SUCCEEDED)
    factory.check(after=DRAIN)

    assert (api.stopping, api.forced, api.started, api.restarts) == ([], [], [], {})


def test_a_run_that_starts_waiting_for_review_later_is_restarted_at_the_next_check(
    factory: Factory, api: FakeApi
) -> None:
    run = api.add("ci", status=RunStatus.WAITING)
    factory.check()
    assert api.stopping == []

    run.long_wait = True  # CI went green: it waits for a review now
    factory.check()
    api.finish("ci")
    factory.check()

    assert (api.stopping, api.started) == (["ci"], ["gh:o/acme#ci"])


def test_a_run_still_active_past_the_drain_limit_is_stopped_and_started_again(factory: Factory, api: FakeApi) -> None:
    api.add("long")
    factory.check(after=DRAIN - timedelta(seconds=1))
    assert api.stopping == []

    factory.check(after=timedelta(seconds=1))
    assert api.stopping == ["long"]
    assert api.restarts["long"].cause == "drain_limit"
    api.finish("long")
    factory.check()
    assert api.started == ["gh:o/acme#long"]


def test_versions_in_quick_succession_leave_each_active_run_its_full_drain_limit(
    limits: Settings, factory: Factory, api: FakeApi
) -> None:
    factory.workers.add(prepare(limits, NEWER))  # a third version, a minute after the second
    started(factory.workers, {"acme": "d" * 40})
    api.sha, api.superseded[NEW] = NEWER, T0 + timedelta(minutes=1)
    api.add("on-old")
    api.add("on-new", sha=NEW)

    factory.check(after=DRAIN - timedelta(seconds=1))
    assert api.stopping == []  # two newer versions landed: neither run loses any of its time

    factory.check(after=timedelta(seconds=1))
    assert api.stopping == ["on-old"]
    factory.check(after=timedelta(minutes=1))
    assert api.stopping == ["on-old", "on-new"]


def test_a_run_that_ignores_its_stop_is_terminated_and_its_task_started_again(factory: Factory, api: FakeApi) -> None:
    api.add("stuck", status=RunStatus.WAITING, long_wait=True)
    factory.check()
    factory.restart()  # the control worker restarts part way: the record is the API's
    factory.check(after=STOP - timedelta(seconds=1))
    assert api.forced == []

    factory.check(after=timedelta(seconds=1))
    assert api.forced == ["stuck"]
    factory.restart()
    factory.check()
    assert api.started == ["gh:o/acme#stuck"]  # from its pushed branch and PR
    assert api.no_handoff == ["gh:o/acme#stuck"]  # not an older run's note: it predates the work this one pushed


def test_a_run_whose_start_fails_does_not_hold_up_the_next_one(factory: Factory, api: FakeApi) -> None:
    api.add("broken", status=RunStatus.WAITING, long_wait=True)
    api.add("review", status=RunStatus.WAITING, long_wait=True)
    api.failing["gh:o/acme#broken"] = UpgradeApiError("starting gh:o/acme#broken answered 502: Temporal is down")
    factory.check()
    api.finish("broken")
    api.finish("review")

    factory.check()
    assert api.started == ["gh:o/acme#review"]
    assert "broken" not in api.done  # tried again at the next check

    del api.failing["gh:o/acme#broken"]
    factory.check()
    assert api.started == ["gh:o/acme#review", "gh:o/acme#broken"]
    assert api.no_handoff == []  # both stopped gracefully: each gets its note


def test_an_api_that_cannot_be_reached_is_retried_at_the_next_check(factory: Factory, api: FakeApi) -> None:
    api.add("review", status=RunStatus.WAITING, long_wait=True)
    api.down = True
    factory.check()
    api.down = False
    factory.check()

    assert api.stopping == ["review"]


def test_the_api_client_reads_the_runs_and_records_each_restart(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str, bytes]] = []
    restart = {"cause": "long_wait", "stop_at": "2026-12-01T12:00:00Z", "forced_at": None, "done_at": None}
    row = {
        "run_id": "r1",
        "project": "acme",
        "task_key": "gh:o/acme#1",
        "status": "waiting",
        "outcome": None,
        "factory_sha": OLD[:12],
        "superseded_at": "2026-12-01T11:00:00Z",
        "long_wait": True,
        "restart": restart | {"note": None},
    }

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, request.content))
        if request.method == "GET":
            return httpx.Response(200, json={"now": "2026-12-01T12:01:00Z", "factory_sha": NEW, "runs": [row]})
        return httpx.Response(200, json=restart | {"note": None})

    transport = httpx.MockTransport(answer)
    monkeypatch.setattr(
        api_client, "make_client", lambda _policy: httpx.Client(base_url="http://x", transport=transport)
    )
    api = HttpUpgradeApi()

    found = api.upgrade_runs()
    api.record_restart("r1", "long_wait")
    api.update_restart("r1", forced=True)
    api.stop("r1", REASON, force=True)

    assert (found.now, found.factory_sha) == (datetime(2026, 12, 1, 12, 1, tzinfo=UTC), NEW)
    assert found.runs == [
        UpgradeRun(
            OpenRun("r1", "gh:o/acme#1", "acme"),
            "waiting",
            None,
            OLD[:12],
            datetime(2026, 12, 1, 11, tzinfo=UTC),
            long_wait=True,
            restart=Restart("long_wait", datetime(2026, 12, 1, 12, tzinfo=UTC), None),
        )
    ]
    assert [(m, p) for m, p, _ in calls[1:]] == [
        ("POST", "/api/v1/upgrade/runs/r1/restart"),
        ("PATCH", "/api/v1/upgrade/runs/r1/restart"),
        ("POST", "/api/v1/runs/r1/stop"),
    ]
    assert b'"force":true' in calls[-1][2].replace(b" ", b"")


@pytest.mark.parametrize("answer", [404, 409, 422])
def test_the_api_client_takes_a_start_refused_by_the_api_as_refused(
    monkeypatch: pytest.MonkeyPatch, answer: int
) -> None:
    bodies: list[bytes] = []

    def reply(request: httpx.Request) -> httpx.Response:
        bodies.append(request.content.replace(b" ", b""))
        return httpx.Response(answer, json={"detail": "cannot start"})

    transport = httpx.MockTransport(reply)
    monkeypatch.setattr(
        api_client, "make_client", lambda _policy: httpx.Client(base_url="http://x", transport=transport)
    )

    assert HttpUpgradeApi().start("gh:o/acme#1", "acme", handoff=False) == '{"detail":"cannot start"}'
    assert b'"handoff":false' in bodies[0]


def test_the_api_client_raises_on_a_start_the_api_could_not_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    transport = httpx.MockTransport(lambda _request: httpx.Response(502, text="Temporal refused the start"))
    monkeypatch.setattr(
        api_client, "make_client", lambda _policy: httpx.Client(base_url="http://x", transport=transport)
    )

    with pytest.raises(UpgradeApiError, match="502"):
        HttpUpgradeApi().start("gh:o/acme#1", "acme")
