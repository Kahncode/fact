"""A breaking migration makes the follower stop the open runs, upgrade, and start their tasks again on the new pin."""

# ruff: noqa: F811 - the tests take the fixtures imported from breaking_fakes by name

import pytest
from breaking_fakes import (
    Factory,
    FakeApi,
    MigratingRemote,
    _running_factory,
    project_settings,  # noqa: F401 - fixture
    remote,  # noqa: F401 - fixture
    workers,  # noqa: F401 - fixture
)
from fact.cli.breaking import read_state
from fact.cli.generations import Generations
from fact.cli.processes import ChildSpec, RunDir
from fact.cli.supervisor import Changes
from fact.cli.upgrade_api import OpenRun
from fact.cli.use import current_pin
from fact.core import generations
from fact.core.enums import RunOutcome
from fact.core.settings import Settings
from follow_fakes import NEW, OLD, started, worker_spec


def _old_workers(workers: Generations) -> list[str]:
    return [generations.worker_name(generations.all_generations(workers.directory)[0])]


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
    factory = _running_factory(project_settings, workers, remote, api)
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
    assert changes == Changes([ChildSpec("api", [NEW]), worker_spec(NEW, newest.id)])
    assert factory.tick() is None  # until its worker made its versions current
    assert api.started == []

    started(workers, {"acme": "c" * 40})
    assert factory.tick() == Changes(stop=old_workers)
    assert [g.factory for g in generations.all_generations(workers.directory)] == [NEW]

    assert factory.tick() is None
    assert api.started == ["gh:o/acme#1", "gh:o/acme#2"]  # manual starts: the hold released, the handoff note given
    assert api.scheduler is True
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
    factory = _running_factory(project_settings, workers, remote, api)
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
    factory = _running_factory(project_settings, workers, remote, api)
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
