"""
A breaking upgrade survives `fact dev` restarting: a new one finishes it, restarts no task twice, keeps a newer pin.
"""

# ruff: noqa: F811 - the tests take the fixtures imported from breaking_fakes by name

import json

from breaking_fakes import (
    FakeApi,
    MigratingRemote,
    _running_factory,
    project_settings,  # noqa: F401 - fixture
    remote,  # noqa: F401 - fixture
    workers,  # noqa: F401 - fixture
)
from fact.cli.generations import Generations
from fact.cli.processes import ChildSpec
from fact.cli.use import current_pin
from fact.core import generations
from fact.core.settings import Settings
from follow_fakes import NEW, pin, started


def test_a_new_fact_dev_finishes_the_breaking_upgrade_the_last_one_left(
    project_settings: Settings, workers: Generations, remote: MigratingRemote
) -> None:
    api = FakeApi(scheduler=False)
    factory = _running_factory(project_settings, workers, remote, api)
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
    factory = _running_factory(project_settings, workers, remote, api)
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
    factory = _running_factory(project_settings, workers, remote, api)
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
