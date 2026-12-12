"""A breaking migration makes the follower stop the open runs, upgrade, and start their tasks again on the new pin."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fact.cli import api_client, follow
from fact.cli.breaking import CHECK_INTERVAL_S, REASON, BreakingUpgrade, read_state
from fact.cli.follow import Follower
from fact.cli.generations import Generations
from fact.cli.processes import ChildSpec, RunDir
from fact.cli.supervisor import Changes
from fact.cli.upgrade_api import RUNS_PAGE, HttpUpgradeApi, OpenRun, UpgradeApiError
from fact.cli.use import current_pin
from fact.core import generations
from fact.core.enums import RunOutcome
from fact.core.migration_rules import API_COMPAT, VERSIONS
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from follow_fakes import NEW, OLD, Clock, Remote, make_workers, pin, started, worker_specs

RUNS = [OpenRun("r1", "gh:o/acme#1", "acme"), OpenRun("r2", "gh:o/acme#2", "acme")]


class FakeApi:
    """The API as the upgrade sees it: open runs, which end `stopped` (or `ended`'s outcome) once `finish` says so."""

    def __init__(self, *, scheduler: bool = True) -> None:
        self.scheduler, self.stopping, self.started = scheduler, list[str](), list[str]()
        self.runs, self.outcomes, self.ended = list(RUNS), dict[str, str](), dict[str, str]()
        self.down = False

    def scheduler_on(self) -> bool:
        if self.down:
            msg = "cannot reach the API"
            raise UpgradeApiError(msg)
        return self.scheduler

    def set_scheduler(self, *, on: bool) -> None:
        self.scheduler = on

    def open_runs(self) -> list[OpenRun]:
        assert not self.scheduler  # off first: no run starts while they are listed
        return [r for r in self.runs if r.run_id not in self.outcomes]

    def stop(self, run_id: str, reason: str) -> None:
        assert reason == REASON
        self.stopping.append(run_id)

    def outcome(self, run_id: str) -> str | None:
        return self.outcomes.get(run_id)

    def finish(self) -> None:
        self.outcomes |= {r: self.ended.get(r, RunOutcome.STOPPED) for r in self.stopping}

    def start(self, task_key: str, project: str, *, handoff: bool = True) -> str | None:
        assert (project, handoff) == ("acme", True)
        self.started.append(task_key)
        return None


def _migrations(checkout: Path, *revisions: tuple[str, str | None, str]) -> None:
    folder = checkout / VERSIONS
    folder.mkdir(parents=True, exist_ok=True)
    for rev, down, body in revisions:
        source = f"revision = {rev!r}\ndown_revision = {down!r}\n"
        if "drop" in body:
            source += "breaking = True\n"
        (folder / f"{rev}.py").write_text(f"{source}\ndef upgrade():\n    {body}\n", encoding="utf-8")


@pytest.fixture
def project_settings(settings: Settings) -> Settings:
    return settings.model_copy(update={"projects": [ProjectRef(name="acme", home="o/acme")]})


@pytest.fixture
def workers(project_settings: Settings, tmp_path: Path) -> Generations:
    manager = make_workers(project_settings, tmp_path / "run")
    _migrations(current_pin(project_settings), ("m1", None, 'op.create_table("a")'))
    return manager


class MigratingRemote(Remote):
    """
    `main`'s new pin adds migration `m2`, with `migration` as its `upgrade()`.

    `m2` is breaking when it drops; with `api_compat` the pin declares that `API_COMPAT` (the old one none, so 1).
    """

    migration = 'op.drop_column("a", "b")'
    api_compat: int | None = None

    def prepare(self, *args: object) -> Path:
        checkout = super().prepare(*args)
        _migrations(checkout, ("m1", None, 'op.create_table("a")'), ("m2", "m1", self.migration))
        if self.api_compat is not None:
            (checkout / API_COMPAT).parent.mkdir(parents=True, exist_ok=True)
            (checkout / API_COMPAT).write_text(f"API_COMPAT = {self.api_compat}\n", encoding="utf-8")
        return checkout


@pytest.fixture
def remote(project_settings: Settings, monkeypatch: pytest.MonkeyPatch) -> MigratingRemote:
    fake = MigratingRemote(project_settings)
    monkeypatch.setattr(follow, "latest", fake.latest)
    monkeypatch.setattr(follow, "prepare", fake.prepare)
    return fake


class Factory:
    """The follower and the breaking upgrade, polled as `fact dev` does; `restart` is a new `fact dev`."""

    def __init__(self, settings: Settings, workers: Generations, remote: MigratingRemote, api: FakeApi) -> None:
        self.settings, self.workers, self.remote, self.api, self.clock = settings, workers, remote, api, Clock()
        self.restart()

    def restart(self) -> None:
        self.breaking = BreakingUpgrade(self.settings, workers=self.workers, log=print, api=self.api, clock=self.clock)
        self.follower = Follower(
            self.settings,
            "main",
            uv="uv",
            workers=self.workers,
            breaking=self.breaking,
            log=print,
            clock=self.clock,
        )

    def tick(self) -> Changes | None:
        self.clock.now += follow.CHECK_INTERVAL_S + CHECK_INTERVAL_S
        found = [c for c in (self.follower(), self.breaking()) if c]
        assert len(found) <= 1
        return found[0] if found else None


def _factory(settings: Settings, workers: Generations, remote: MigratingRemote, api: FakeApi) -> Factory:
    factory = Factory(settings, workers, remote, api)
    remote.main = NEW
    assert factory.tick() is None  # breaking: the new pin is prepared, not current
    assert current_pin(settings).name == OLD
    return factory


def _old_workers(workers: Generations) -> list[str]:
    return list(generations.worker_names(generations.all_generations(workers.directory)[0]))


@pytest.mark.parametrize(
    ("migration", "api_compat"),
    [('op.drop_column("a", "b")', None), ('op.create_table("b")', 2)],
    ids=["breaking migration", "api refuses older generations"],
)
def test_a_breaking_upgrade_stops_the_runs_upgrades_and_starts_their_tasks_again(
    project_settings: Settings, workers: Generations, remote: MigratingRemote, migration: str, api_compat: int | None
) -> None:
    remote.migration, remote.api_compat = migration, api_compat
    api = FakeApi()
    factory = _factory(project_settings, workers, remote, api)
    old_workers = _old_workers(workers)

    assert factory.tick() is None
    assert (api.scheduler, api.stopping) == (False, ["r1", "r2"])
    assert factory.tick() is None  # the runs write their handoff notes on their own generation
    assert current_pin(project_settings).name == OLD

    api.finish()
    changes = factory.tick()
    newest = generations.newest(workers.directory)
    assert newest is not None
    assert newest.factory == NEW
    assert changes == Changes([ChildSpec("api", [NEW]), *worker_specs(NEW, newest.id)])
    assert factory.tick() is None  # until its worker made its versions current
    assert api.started == []

    started(workers, {"acme": "c" * 40})
    assert factory.tick() == Changes(stop=old_workers)
    assert [g.factory for g in generations.all_generations(workers.directory)] == [NEW]

    assert factory.tick() is None
    assert api.started == ["gh:o/acme#1", "gh:o/acme#2"]  # manual starts: the hold released, the handoff note given
    assert api.scheduler is True
    assert not factory.breaking.active


def test_a_new_fact_dev_finishes_the_breaking_upgrade_the_last_one_left(
    project_settings: Settings, workers: Generations, remote: MigratingRemote
) -> None:
    api = FakeApi(scheduler=False)
    factory = _factory(project_settings, workers, remote, api)
    factory.tick()
    api.finish()

    factory.restart()  # `fact dev` was killed while the runs stopped
    factory.tick()
    started(workers, {"acme": "c" * 40})
    factory.tick()
    factory.tick()

    assert api.started == ["gh:o/acme#1", "gh:o/acme#2"]
    assert api.scheduler is False  # it was off before the upgrade
    assert current_pin(project_settings).name == NEW
    assert not factory.breaking.active


def test_a_task_restarted_before_a_crash_is_not_started_twice(
    project_settings: Settings, workers: Generations, remote: MigratingRemote
) -> None:
    api = FakeApi()
    factory = _factory(project_settings, workers, remote, api)
    state = factory.breaking.path
    factory.tick()
    api.finish()
    factory.tick()
    started(workers, {"acme": "c" * 40})
    factory.tick()
    data = json.loads(state.read_text(encoding="utf-8"))
    state.write_text(json.dumps({**data, "restarted": ["r1"]}), encoding="utf-8")

    factory.restart()
    factory.tick()

    assert api.started == ["gh:o/acme#2"]


def test_a_pin_made_during_the_upgrade_replaces_its_own(
    project_settings: Settings, workers: Generations, remote: MigratingRemote
) -> None:
    api = FakeApi()
    factory = _factory(project_settings, workers, remote, api)
    factory.tick()
    api.finish()
    factory.tick()  # NEW current, its generation starting
    newer = "e" * 40
    pin(project_settings, newer)  # `fact use main` before a restarted `fact dev`

    factory.restart()
    assert factory.tick() is None
    assert current_pin(project_settings).name == newer  # not set back to NEW
    changes = workers()
    assert changes is not None
    assert ChildSpec("api", [newer]) in changes.start
    started(workers, {"acme": "c" * 40})
    factory.tick()
    factory.tick()

    assert [g.factory for g in generations.all_generations(workers.directory)] == [newer]
    assert api.started == ["gh:o/acme#1", "gh:o/acme#2"]
    assert not factory.breaking.active


def _finish_upgrade(factory: Factory, workers: Generations) -> None:
    factory.tick()
    started(workers, {"acme": "c" * 40})
    factory.tick()
    factory.tick()


def test_a_run_started_as_the_scheduler_went_off_is_stopped_and_started_again_too(
    project_settings: Settings, workers: Generations, remote: MigratingRemote
) -> None:
    api = FakeApi()
    factory = _factory(project_settings, workers, remote, api)
    factory.tick()
    api.runs.append(OpenRun("r3", "gh:o/acme#3", "acme"))  # a scheduler tick under way started it after the listing
    api.finish()

    assert factory.tick() is None  # r3 recorded
    assert factory.tick() is None
    assert api.stopping == ["r1", "r2", "r3"]
    assert current_pin(project_settings).name == OLD  # not upgraded while r3 runs on the old generation

    api.finish()
    _finish_upgrade(factory, workers)

    assert api.started == ["gh:o/acme#1", "gh:o/acme#2", "gh:o/acme#3"]


def test_a_run_that_ended_otherwise_while_stopping_is_not_started_again(
    project_settings: Settings, workers: Generations, remote: MigratingRemote
) -> None:
    api = FakeApi()
    api.ended = {"r1": RunOutcome.SUCCEEDED}
    factory = _factory(project_settings, workers, remote, api)
    factory.tick()
    api.finish()
    _finish_upgrade(factory, workers)

    assert api.started == ["gh:o/acme#2"]
    assert not factory.breaking.active


def test_the_api_down_as_a_breaking_upgrade_begins_is_retried_at_the_next_check(
    project_settings: Settings, workers: Generations, remote: MigratingRemote
) -> None:
    api = FakeApi()
    api.down = True
    factory = Factory(project_settings, workers, remote, api)
    remote.main = NEW

    assert factory.tick() is None  # printed, not raised: `fact dev --follow` keeps going
    assert not factory.breaking.active

    api.down = False
    factory.tick()
    assert factory.breaking.active


@pytest.mark.parametrize("api_compat", [None, 1], ids=["no API_COMPAT", "API_COMPAT unchanged"])
def test_an_upgrade_with_only_additive_migrations_stops_no_run(
    project_settings: Settings, workers: Generations, remote: MigratingRemote, api_compat: int | None
) -> None:
    api = FakeApi()
    remote.migration, remote.api_compat = 'op.create_table("b")', api_compat
    factory = Factory(project_settings, workers, remote, api)
    remote.main = NEW

    assert factory.tick() is not None  # the new generation starts at once

    assert current_pin(project_settings).name == NEW
    assert read_state(factory.breaking.path) is None
    assert (api.scheduler, api.stopping) == (True, [])


def test_the_upgrade_file_is_not_taken_for_a_process_record(project_settings: Settings) -> None:
    run_dir = RunDir(project_settings.data_dir / "run")
    run_dir.path.mkdir(parents=True)
    (run_dir.path / "upgrade.json").write_text("{}", encoding="utf-8")

    assert run_dir.records() == {}
    assert (run_dir.path / "upgrade.json").exists()


def test_the_api_client_reads_open_runs_and_takes_a_refused_start_as_done(monkeypatch: pytest.MonkeyPatch) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/projects":  # the registry
            return httpx.Response(200, json=[{"name": "acme"}])
        if request.method == "GET" and request.url.path == "/api/v1/runs":
            status = request.url.params["status"]
            return httpx.Response(200, json=[{"id": "r1", "task_key": "gh:o/acme#1"}] if status == "waiting" else [])
        return httpx.Response(409, json={"detail": "gh:o/acme#1 already has an active run"})

    transport = httpx.MockTransport(answer)
    monkeypatch.setattr(
        api_client, "make_client", lambda _policy: httpx.Client(base_url="http://x", transport=transport)
    )
    api = HttpUpgradeApi()

    assert api.open_runs() == [OpenRun("r1", "gh:o/acme#1", "acme")]
    assert api.start("gh:o/acme#1", "acme") == '{"detail":"gh:o/acme#1 already has an active run"}'
    api.stop("r1", REASON)  # already ended: nothing more to do


def test_the_api_client_pages_past_a_full_page_without_skipping_a_run(monkeypatch: pytest.MonkeyPatch) -> None:
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    waiting = [
        {"id": f"r{n}", "task_key": f"gh:o/acme#{n}", "created_at": (t0 - timedelta(minutes=n)).isoformat()}
        for n in range(RUNS_PAGE + 1)
    ]  # newest first, as the API lists them
    pages: list[dict[str, str]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/projects":  # the registry
            return httpx.Response(200, json=[{"name": "acme"}])
        params = dict(request.url.params)
        if params["status"] != "waiting":
            return httpx.Response(200, json=[])
        pages.append(params)
        until = datetime.fromisoformat(params["until"]) if "until" in params else None
        rows = [r for r in waiting if until is None or datetime.fromisoformat(r["created_at"]) < until]
        page = rows[int(params.get("offset", 0)) :][: int(params["limit"])]
        waiting.pop(0)  # a run finishes between two pages: an offset would now skip one
        return httpx.Response(200, json=page)

    transport = httpx.MockTransport(answer)
    monkeypatch.setattr(
        api_client, "make_client", lambda _policy: httpx.Client(base_url="http://x", transport=transport)
    )

    found = HttpUpgradeApi().open_runs()

    assert sorted(r.run_id for r in found) == sorted(f"r{n}" for n in range(RUNS_PAGE + 1))
    assert [p.get("until") is None for p in pages] == [True, False]  # a full page, then a short one after it
