"""Fakes shared by the breaking upgrade tests: the API, a `main` whose new pin migrates, `fact dev`'s follower."""

from pathlib import Path

import pytest
from fact.cli import follow
from fact.cli.breaking import CHECK_INTERVAL_S, REASON, BreakingUpgrade
from fact.cli.follow import Follower
from fact.cli.generations import Generations
from fact.cli.supervisor import Changes
from fact.cli.upgrade_api import OpenRun, UpgradeApiError
from fact.cli.use import current_pin
from fact.core.enums import RunOutcome
from fact.core.migration_rules import API_COMPAT, VERSIONS
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from follow_fakes import NEW, OLD, Clock, Remote, make_workers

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

    def start(self, task_key: str, project: str, *, handoff: bool = True, restart_of: str | None = None) -> str | None:  # noqa: ARG002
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
