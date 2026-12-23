"""`fact dev --pinned` runs a control worker and a runner per generation that should run, and stops drained ones."""

from dataclasses import replace
from pathlib import Path

import psutil
import pytest
from fact.cli.drainage import CannotTell, InUseAnswer, Version
from fact.cli.generations import CHECK_INTERVAL_S, Generations
from fact.cli.processes import ChildSpec, RunDir
from fact.cli.supervisor import Changes
from fact.cli.use import factory_checkout
from fact.core import generations
from fact.core.generations import Generation, version_id
from fact.core.process_records import ProcessRecord
from fact.core.settings import Settings
from follow_fakes import worker_specs

A, B = "a" * 40, "b" * 40
HOME = "c" * 40


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class Temporal:
    """The versions Temporal says need a worker; None while it cannot be asked."""

    def __init__(self) -> None:
        self.in_use: set[Version] | None = set()

    def __call__(self, versions: list[Version]) -> InUseAnswer:
        return CannotTell("down") if self.in_use is None else self.in_use & set(versions)


def _pin(settings: Settings, sha: str) -> Path:
    checkout = factory_checkout(settings, sha)
    checkout.mkdir(parents=True, exist_ok=True)
    (settings.pinned_dir / "current").write_text(f"{sha}\n", encoding="utf-8")
    (checkout / "pyproject.toml").write_text("", encoding="utf-8")
    return checkout


@pytest.fixture
def temporal() -> Temporal:
    return Temporal()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def manager(settings: Settings, temporal: Temporal, clock: Clock) -> Generations:
    return Generations(
        settings,
        worker_spec=lambda checkout, g: worker_specs(checkout.name, g.id),
        api_spec=lambda checkout: [ChildSpec("api", [checkout.name]), ChildSpec("sync", [checkout.name])],
        in_use=temporal,
        ready=lambda checkout: checkout.is_dir(),
        log=lambda _: None,
        clock=clock,
    )


def _tick(manager: Generations, clock: Clock) -> Changes | None:
    clock.now += CHECK_INTERVAL_S
    return manager()


def _record_home(settings: Settings, generation: Generation, home: str = HOME) -> Generation:
    """Record a home SHA and its config version (here the same text), as the generation's worker does at its first start."""
    recorded = Generation(generation.id, generation.factory, {"acme": home}, {"acme": home})
    generations.write(generations.generations_dir(settings.data_dir), recorded)
    return recorded


def test_fact_use_starts_a_new_generation_next_to_the_old_one_which_stops_once_drained(
    settings: Settings, manager: Generations, temporal: Temporal, clock: Clock, tmp_path: Path
) -> None:
    control_a, runner_a = manager.initial(_pin(settings, A), RunDir(tmp_path / "run"))
    gen_a = _record_home(settings, generations.newest(manager.directory))
    assert (control_a.argv, runner_a.argv) == ([A, gen_a.id, "control"], [A, gen_a.id, "runner"])
    assert _tick(manager, clock) is None

    _pin(settings, B)  # `fact use main` while `fact dev` runs
    temporal.in_use = set(gen_a.versions())  # A is still current until B's worker starts
    changes = _tick(manager, clock)

    assert changes is not None
    gen_b = generations.newest(manager.directory)
    assert gen_b.factory == B
    # the API from B's pin, then B's workers
    assert [s.argv for s in changes.start] == [
        [B],
        [B],
        [B, gen_b.id, "control"],
        [B, gen_b.id, "runner"],
    ]  # the API and the sync of B
    assert changes.stop == ()

    assert _tick(manager, clock) is None  # A's run waits for review: DRAINING
    temporal.in_use = set()  # its PR merged and the run ended: DRAINED
    assert _tick(manager, clock) == Changes(stop=generations.worker_names(gen_a))  # both, as one generation
    assert _tick(manager, clock) is None


def test_an_older_generation_keeps_its_workers_while_only_a_built_in_run_is_open_on_it(
    settings: Settings, manager: Generations, temporal: Temporal, clock: Clock, tmp_path: Path
) -> None:
    manager.initial(_pin(settings, A), RunDir(tmp_path / "run"))
    gen_a = replace(_record_home(settings, generations.newest(manager.directory)), builtins={"acme": HOME})
    generations.write(manager.directory, gen_a)
    _pin(settings, B)
    temporal.in_use = {("builtin-acme", version_id(A, HOME))}  # an AI edit waits for its person; `wf-acme` drained

    upgraded = _tick(manager, clock)

    assert upgraded is not None
    assert upgraded.stop == ()
    assert _tick(manager, clock) is None
    temporal.in_use = set()  # the edit ended
    assert _tick(manager, clock) == Changes(stop=generations.worker_names(gen_a))


def test_after_a_reboot_every_generation_with_runs_starts_from_its_own_pin(
    settings: Settings, manager: Generations, temporal: Temporal, clock: Clock, tmp_path: Path
) -> None:
    directory = generations.generations_dir(settings.data_dir)
    _pin(settings, A)
    gen_old = _record_home(settings, generations.create(directory, A), "e" * 40)  # drained: never started again
    gen_a = _record_home(settings, generations.create(directory, A))
    gen_b = _record_home(settings, generations.create(directory, B))
    temporal.in_use = None  # Temporal is starting

    workers = manager.initial(_pin(settings, B), RunDir(tmp_path / "run"))
    assert [w.name for w in workers] == [f"worker-{gen_b.id}-control", f"worker-{gen_b.id}-runner"]  # at once
    assert _tick(manager, clock) is None  # nothing is known yet: nothing starts or stops

    temporal.in_use = {*gen_a.versions(), *gen_b.versions()}
    changes = _tick(manager, clock)

    assert changes is not None
    assert [s.argv for s in changes.start] == [[A, gen_a.id, "control"], [A, gen_a.id, "runner"]]
    assert gen_old.id not in manager.running
    assert generations.newest(directory) == gen_b  # no new generation for a pin already served


def test_a_generation_whose_pin_is_gone_is_not_started(
    settings: Settings, manager: Generations, temporal: Temporal, clock: Clock, tmp_path: Path
) -> None:
    directory = generations.generations_dir(settings.data_dir)
    gone = _record_home(settings, generations.create(directory, "d" * 40))
    manager.initial(_pin(settings, B), RunDir(tmp_path / "run"))
    temporal.in_use = set(gone.versions())

    assert _tick(manager, clock) is None


def test_a_restarted_fact_dev_adopts_an_older_generations_live_worker(
    settings: Settings, manager: Generations, tmp_path: Path
) -> None:
    directory = generations.generations_dir(settings.data_dir)
    _pin(settings, A)
    gen_a = _record_home(settings, generations.create(directory, A))
    run_dir = RunDir(tmp_path / "run")
    me = psutil.Process()  # stands in for A's control worker, still running from the last `fact dev`
    name = f"worker-{gen_a.id}-control"
    run_dir.write(name, ProcessRecord(name, A, me.pid, me.create_time(), None, [A, gen_a.id, "control"]))

    workers = manager.initial(_pin(settings, B), run_dir)

    newest = generations.newest(directory).id
    assert [w.argv for w in workers] == [
        [B, newest, "control"],
        [B, newest, "runner"],
        [A, gen_a.id, "control"],
        [A, gen_a.id, "runner"],  # its runner too: the generation's processes go together
    ]


def test_a_generation_whose_worker_fails_to_start_leaves_the_previous_current_and_is_retried(
    settings: Settings, manager: Generations, clock: Clock, tmp_path: Path
) -> None:
    manager.initial(_pin(settings, A), RunDir(tmp_path / "run"))
    gen_a = _record_home(settings, generations.newest(manager.directory))
    generations.mark_started(manager.directory, gen_a.id)
    _pin(settings, B)
    changes = _tick(manager, clock)
    assert changes is not None
    gen_b = generations.newest(manager.directory)

    assert manager.exited(f"worker-{gen_b.id}-control", 1) is False  # not started again: it exited before its start
    assert manager.exited(f"worker-{gen_b.id}-runner", 1) is False  # its runner exits with the generation gone

    assert generations.newest(manager.directory) == gen_a  # still current
    retry = _tick(manager, clock)
    assert retry is not None
    # the same generation again; the API already runs B
    assert [s.argv for s in retry.start] == [[B, gen_b.id, "control"], [B, gen_b.id, "runner"]]
    generations.mark_started(manager.directory, gen_b.id)
    assert manager.exited(f"worker-{gen_b.id}-control", 1) is True  # a crash once started: started again
    assert manager.exited(f"worker-{gen_b.id}-runner", 1) is True


def test_a_home_commit_outside_fact_stops_the_older_generations_worker_once_the_newest_started(
    settings: Settings, manager: Generations, temporal: Temporal, clock: Clock, tmp_path: Path
) -> None:
    checkout = _pin(settings, A)
    manager.initial(checkout, RunDir(tmp_path / "run"))
    older = _record_home(settings, generations.newest(manager.directory))
    worker, _ = manager.add(checkout)  # the follower saw the home move
    newest = generations.newest(manager.directory)
    same_tree = Generation(newest.id, A, {"acme": "e" * 40}, dict(older.configs))  # another home SHA, same `.fact/`
    generations.write(manager.directory, same_tree)
    temporal.in_use = set(older.versions())  # the shared version is current

    assert worker.argv == [A, newest.id, "control"]
    assert _tick(manager, clock) is None  # the newest's worker is not through its start yet: the older one stays
    generations.mark_started(manager.directory, newest.id)
    assert _tick(manager, clock) == Changes(stop=generations.worker_names(older))  # the newest polls its build ids
