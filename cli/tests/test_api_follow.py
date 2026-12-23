"""`fact runner` and `fact control` follow the API's version, and serve every older version with open runs."""

from pathlib import Path
from typing import Any

import httpx
import pytest
from fact.cli.api_follow import ApiFollower, parse, reader, with_pins
from fact.cli.drainage import Version
from fact.cli.generations import CHECK_INTERVAL_S as DRAIN_CHECK_S
from fact.cli.generations import Generations
from fact.cli.processes import ChildSpec, RunDir
from fact.cli.supervisor import chain
from fact.cli.use import PinError, current_file
from fact.core import generations
from fact.core.settings import Settings
from follow_fakes import HOME, NEW, OLD, Clock, prepare

CONFIG = "f" * 40
OLD_BUILD, NEW_BUILD = f"{OLD[:12]}+{CONFIG}", f"{NEW[:12]}+{CONFIG}"
TWO_MINUTES = 120.0


class FakeApi:
    """`GET /api/v1/version` as the API answers it: its factory SHA, and the open runs' versions."""

    def __init__(self) -> None:
        self.sha = OLD
        self.open: dict[str, list[str]] = {}  # factory SHA to the build ids of its open runs
        self.down = False

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/version"
        if self.down:
            return httpx.Response(503)
        found = [
            {
                "factory_sha": sha,
                "pinned": [
                    {"project": "acme", "build_id": b, "home_sha": HOME, "config_version": CONFIG} for b in builds
                ],
            }
            for sha, builds in self.open.items()
            if builds
        ]
        body: dict[str, Any] = {"fact_version": "0.1.0", "factory_sha": self.sha, "open": found}
        return httpx.Response(200, json=body)


class Temporal:
    """Which versions Temporal still needs a worker for."""

    def __init__(self) -> None:
        self.in_use: set[Version] = set()
        self.asked: list[Version] = []

    def __call__(self, versions: list[Version]) -> set[Version]:
        self.asked += versions
        return {v for v in versions if v in self.in_use}


@pytest.fixture
def api() -> FakeApi:
    return FakeApi()


@pytest.fixture
def temporal() -> Temporal:
    return Temporal()


def _follower(  # noqa: PLR0913
    settings: Settings,
    api: FakeApi,
    temporal: Temporal,
    clock: Clock,
    *,
    runner: bool,
    broken: set[str] | None = None,
) -> tuple[ApiFollower, Generations]:
    role = "runner" if runner else "control"
    workers = Generations(
        settings,
        worker_spec=lambda checkout, g: [ChildSpec(f"worker-{g.id}-{role}", [checkout.name, g.id, role])],
        api_spec=None,
        in_use=temporal,
        ready=lambda checkout: checkout.is_dir(),
        log=lambda _: None,
        clock=clock,
    )
    http = httpx.Client(base_url="http://api", transport=httpx.MockTransport(api.handle))
    broken = set() if broken is None else broken  # the SHAs that cannot be pinned, while they are in it

    def prepared(sha: str) -> Path:
        whole = next(s for s in (OLD, NEW) if s.startswith(sha))
        if whole in broken:
            msg = f"{whole} is not in upgrade.repository"
            raise PinError(msg)
        return prepare(settings, whole)

    follower = ApiFollower(
        settings, read=reader(http), prepare=prepared, workers=workers, runner=runner, log=lambda _: None, clock=clock
    )
    return follower, workers


def _run_for(seconds: float, clock: Clock, poll: Any) -> list[ChildSpec]:  # noqa: ANN401
    """Poll as the supervisor does, every 5 s for `seconds`; return every child it asked to start."""
    started: list[ChildSpec] = []
    end = clock.now + seconds
    while clock.now < end:
        clock.now += 5.0
        if changes := poll():
            started += changes.start
    return started


@pytest.mark.parametrize("runner", [True, False], ids=["runner", "control"])
def test_a_version_bump_starts_the_new_version_next_to_the_old_within_two_minutes(
    settings: Settings,
    api: FakeApi,
    temporal: Temporal,
    tmp_path: Path,
    runner: bool,  # noqa: FBT001
) -> None:
    clock = Clock()
    follower, workers = _follower(settings, api, temporal, clock, runner=runner)
    first = follower.start(RunDir(tmp_path / "run"))
    old = generations.newest(workers.directory)
    assert old is not None
    assert [s.argv[:2] for s in first] == [[OLD, old.id]]
    if not runner:  # its worker records the projects it loaded, and marks the generation started
        generations.write(workers.directory, generations.Generation(old.id, OLD, {"acme": HOME}, {"acme": CONFIG}))
        generations.mark_started(workers.directory, old.id)
    api.sha, api.open = NEW, {OLD: [OLD_BUILD]}  # the API was deployed; a run is still active on the old version
    temporal.in_use = {("wf-acme", OLD_BUILD)}

    started = _run_for(TWO_MINUTES, clock, chain(follower, workers))

    new = generations.newest(workers.directory)
    assert new is not None
    assert new.factory == NEW
    assert [s.argv[:2] for s in started] == [[NEW, new.id]]  # nothing else: the old one keeps running
    assert current_file(settings).read_text(encoding="utf-8").strip() == NEW
    assert generations.started(workers.directory, new.id) == runner  # no control worker here marks a runner's
    assert ("wf-acme", OLD_BUILD) in temporal.asked  # its drainage is asked about the old version's runs


def test_a_control_worker_restarted_on_an_empty_disk_serves_each_older_version_with_open_runs(
    settings: Settings, api: FakeApi, temporal: Temporal, tmp_path: Path
) -> None:
    api.sha, api.open = NEW, {OLD[:12]: [OLD_BUILD], NEW: [NEW_BUILD]}  # an old run known by its build id alone
    temporal.in_use = {("wf-acme", OLD_BUILD)}
    clock = Clock()
    follower, workers = _follower(settings, api, temporal, clock, runner=False)

    first = follower.start(RunDir(tmp_path / "run"))
    started = _run_for(DRAIN_CHECK_S, clock, workers)

    old, new = generations.all_generations(workers.directory)
    assert (old.factory, new.factory) == (OLD, NEW)  # the API's own is newest: only it makes its versions current
    assert old.projects == {"acme": HOME}  # its worker loads the version its runs are pinned to, never the head
    assert old.versions() == [("wf-acme", OLD_BUILD)]
    assert new.projects == {}  # loaded at its head, then recorded by its worker
    assert new.draining == {"acme": {HOME: CONFIG}}  # its own open runs' version, served again too
    assert [s.argv[:2] for s in first] == [[NEW, new.id]]
    assert [s.argv[:2] for s in started] == [[OLD, old.id]]  # the old one's runs carry on


def test_an_older_version_with_only_a_built_in_run_open_is_served_as_built_in_never_from_the_projects_home() -> None:
    pin = {"project": "acme", "build_id": OLD_BUILD, "home_sha": OLD, "config_version": CONFIG, "built_in": True}
    version = parse({"fact_version": "0.1.0", "factory_sha": NEW, "open": [{"factory_sha": OLD, "pinned": [pin]}]})
    older = generations.Generation(f"1-{OLD[:12]}", OLD)

    served = with_pins(older, version.pinned_to(older))

    assert (served.versions(), served.projects) == ([("builtin-acme", OLD_BUILD)], {})


def test_an_old_versions_workers_stop_once_its_last_active_run_ends(
    settings: Settings, api: FakeApi, temporal: Temporal, tmp_path: Path
) -> None:
    clock = Clock()
    follower, workers = _follower(settings, api, temporal, clock, runner=True)
    follower.start(RunDir(tmp_path / "run"))
    api.sha, api.open = NEW, {OLD: [OLD_BUILD]}
    temporal.in_use = {("wf-acme", OLD_BUILD)}
    poll = chain(follower, workers)
    _run_for(TWO_MINUTES, clock, poll)
    old = generations.all_generations(workers.directory)[0]
    assert old.versions() == [("wf-acme", OLD_BUILD)]  # a runner records nothing: the API's runs say what it serves

    api.open, temporal.in_use = {}, set()  # its last run ended: Temporal reports the version drained
    stopped: list[str] = []
    end = clock.now + DRAIN_CHECK_S
    while clock.now < end:
        clock.now += 5.0
        if changes := poll():
            stopped += changes.stop

    assert f"worker-{old.id}-runner" in stopped
    assert all(not name.startswith(f"worker-{generations.newest(workers.directory).id}") for name in stopped)


def test_a_check_the_api_fails_is_retried_at_the_next(
    settings: Settings, api: FakeApi, temporal: Temporal, tmp_path: Path
) -> None:
    clock = Clock()
    follower, _ = _follower(settings, api, temporal, clock, runner=True)
    follower.start(RunDir(tmp_path / "run"))
    api.sha, api.down = NEW, True

    assert _run_for(settings.upgrade.poll_seconds, clock, follower) == []
    api.down = False
    assert [s.argv[0] for s in _run_for(settings.upgrade.poll_seconds, clock, follower)] == [NEW]


def test_an_older_version_that_cannot_be_pinned_keeps_the_apis_from_starting_and_is_retried(
    settings: Settings, api: FakeApi, temporal: Temporal, tmp_path: Path
) -> None:
    api.sha, api.open = NEW, {OLD: [OLD_BUILD]}
    temporal.in_use = {("wf-acme", OLD_BUILD)}
    clock, broken = Clock(), {OLD}
    follower, workers = _follower(settings, api, temporal, clock, runner=False, broken=broken)

    first = follower.start(RunDir(tmp_path / "run"))

    (new,) = generations.all_generations(workers.directory)
    assert new.factory == NEW
    assert [s.argv[:2] for s in first] == [[NEW, new.id]]  # the API's version is served all the same
    generations.write(workers.directory, generations.Generation(new.id, NEW, {"acme": HOME}, {"acme": CONFIG}))
    generations.mark_started(workers.directory, new.id)
    poll = chain(follower, workers)
    assert _run_for(TWO_MINUTES, clock, poll) == []  # still failing: retried at each check, nothing else changes

    broken.clear()  # the SHA can be fetched again
    started = _run_for(TWO_MINUTES, clock, poll)

    found = generations.all_generations(workers.directory)
    assert [g.factory for g in found] == [NEW, OLD, NEW]  # the API's version newest again, so it stays current
    old, newest = found[1], found[2]
    assert old.versions() == [("wf-acme", OLD_BUILD)]
    assert sorted(s.argv[:2] for s in started) == sorted([[NEW, newest.id], [OLD, old.id]])  # its runs carry on
