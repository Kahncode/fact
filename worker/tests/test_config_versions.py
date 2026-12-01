"""The worker loads a project's new `.fact/` version beside the old one, drains the old one, and refuses a broken one."""

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path

from fact.sdk.base import FactWorkflow
from fact.worker.config_versions import TRANSIENT_ROUNDS, ConfigVersions, VersionOps
from fact.worker.generation import Refused
from fact.worker.loader import IncompatibleProjectError, ProjectWorkflows, WorkflowLoadError, version_id
from fact.worker.sandboxes import DockerUnavailableError

FACTORY = "f" * 40
OLD_SHA, NEW_SHA, BROKEN_SHA = "1" * 40, "2" * 40, "3" * 40


def version(sha: str, config: str | None = None, project: str = "acme") -> ProjectWorkflows:
    config = config or "c" + sha[1:]
    workflows = (FactWorkflow,)  # never run here: only its presence counts
    return ProjectWorkflows(
        project, f"o/{project}", sha, Path(sha), version_id(FACTORY, config), workflows, config_version=config
    )


@dataclass
class World:
    """Git, Temporal and the API as the manager sees them."""

    head: str = OLD_SHA
    pinned: dict[str, int] = field(default_factory=dict)  # build id to its open runs
    current: str | None = None
    polling: set[str] = field(default_factory=set)  # build ids whose workers run
    refusals: list[Refused] = field(default_factory=list)
    records: list[tuple[str, ...]] = field(default_factory=list)
    configs: dict[str, str] = field(default_factory=dict)  # home SHA to its `.fact/` tree, when not the default
    failing: list[Exception] = field(default_factory=list)  # what the next loads raise, one each
    loads: list[str] = field(default_factory=list)  # the SHAs loaded
    swapped: asyncio.Event = field(default_factory=asyncio.Event)  # a version was made current
    registry: dict[str, str] = field(default_factory=lambda: {"acme": "o/acme"})  # the projects the API lists
    dropped: list[str] = field(default_factory=list)  # each removal of a deleted project tried
    drop_failing: list[Exception] = field(default_factory=list)  # what the next removals raise, one each
    on_disk: set[str] = field(default_factory=set)  # the projects whose pins or record the worker still keeps

    def ops(self) -> VersionOps:
        @asynccontextmanager
        async def start(v: ProjectWorkflows) -> AsyncIterator[None]:
            self.polling.add(v.version)
            try:
                yield
            finally:
                self.polling.discard(v.version)

        async def head(_home: str) -> str:
            return self.head

        async def tree(_v: ProjectWorkflows, sha: str) -> str:
            return self.configs.get(sha, "c" + sha[1:])

        async def load(_project: str, _home: str, sha: str) -> ProjectWorkflows:
            self.loads.append(sha)
            if self.failing:
                raise self.failing.pop(0)
            if sha == BROKEN_SHA:
                msg = "project acme: .fact/ fails fact.sdk.check: workflows/x.py imports temporalio"
                raise IncompatibleProjectError(msg, home_sha=sha)
            return version(sha, self.configs.get(sha))

        async def make_current(v: ProjectWorkflows) -> None:
            self.current = v.version
            self.swapped.set()

        async def drained(v: ProjectWorkflows) -> bool:
            return v.version != self.current and self.pinned.get(v.version, 0) == 0

        async def refused(item: Refused) -> None:
            self.refusals.append(item)

        return VersionOps(
            start=start,
            head=head,
            tree=tree,
            load=load,
            make_current=make_current,
            drained=drained,
            refused=refused,
            replaced=lambda old, new: self.records.append(("replaced", old and old.home_sha, new.home_sha)),
            forgot=lambda v: self.records.append(("drained", v.home_sha)),
            homes=self.homes,
            drop=self.drop,
            kept=self.kept,
        )

    async def drop(self, project: str) -> None:
        self.dropped.append(project)
        if self.drop_failing:
            raise self.drop_failing.pop(0)
        self.on_disk.discard(project)

    async def kept(self) -> set[str]:
        return set(self.on_disk)

    async def homes(self) -> dict[str, str]:
        return dict(self.registry)


async def _started(world: World, *, watch: bool = True) -> ConfigVersions:
    versions = ConfigVersions(world.ops(), watch=lambda: watch)
    old = version(OLD_SHA)
    await versions.start([old], [])
    world.current = old.version
    return versions


async def test_a_new_version_is_current_beside_the_old_which_stops_once_its_last_run_ends() -> None:
    world = World()
    versions = await _started(world)
    old, new = version(OLD_SHA).version, version(NEW_SHA).version
    world.pinned[old] = 1  # a run started on the old version is still open
    world.head = NEW_SHA

    await versions.check()

    assert world.current == new
    assert world.polling == {old, new}  # both in this process: the old one serves its run
    assert world.records == [("replaced", OLD_SHA, NEW_SHA)]

    await versions.check()
    assert old in world.polling  # still pinned

    world.pinned[old] = 0
    await versions.check()

    assert world.polling == {new}
    assert world.records[-1] == ("drained", OLD_SHA)
    await versions.aclose()
    assert world.polling == set()


async def test_a_version_failing_the_check_leaves_the_current_one_and_notifies_once() -> None:
    world = World()
    versions = await _started(world)
    old = version(OLD_SHA).version
    world.head = BROKEN_SHA

    await versions.check()
    await versions.check()  # the same SHA is not checked (nor notified) again

    assert world.current == old
    assert world.polling == {old}
    assert [(r.project, r.home_sha, r.incompatible) for r in world.refusals] == [("acme", BROKEN_SHA, False)]
    assert "imports temporalio" in world.refusals[0].error
    assert world.records == []

    world.head = NEW_SHA  # the fix lands
    await versions.check()
    assert world.current == version(NEW_SHA).version


async def test_a_commit_outside_fact_keeps_the_version_without_loading_it() -> None:
    world = World(configs={NEW_SHA: version(OLD_SHA).config_version})
    versions = await _started(world)
    world.head = NEW_SHA

    await versions.check()

    assert world.current == version(OLD_SHA).version
    assert world.loads == []  # no checkout, no import, no sandbox build
    assert world.records == []


async def test_a_transient_load_failure_is_tried_again_and_only_logged() -> None:
    world = World(failing=[WorkflowLoadError("git clone failed"), OSError("WinError 32")])
    versions = await _started(world)
    world.head = NEW_SHA

    await versions.check()
    await versions.check()
    assert world.current == version(OLD_SHA).version
    await versions.check()  # the clone works again

    assert world.loads == [NEW_SHA] * 3
    assert world.current == version(NEW_SHA).version
    assert world.refusals == []


async def test_the_same_sha_failing_transiently_round_after_round_is_notified_once() -> None:
    world = World(failing=[WorkflowLoadError("git clone failed")] * (TRANSIENT_ROUNDS + 2))
    versions = await _started(world)
    world.head = NEW_SHA

    for _ in range(TRANSIENT_ROUNDS + 2):
        await versions.check()

    assert [(r.home_sha, r.error) for r in world.refusals] == [(NEW_SHA, "git clone failed")]


async def test_no_error_ends_the_watch() -> None:
    world = World(failing=[DockerUnavailableError("docker info failed")] * TRANSIENT_ROUNDS)
    versions = await _started(world)
    world.head = NEW_SHA
    watch = asyncio.create_task(versions.run(0))
    try:
        async with asyncio.timeout(5):  # a first round failed on Docker; a later one loads it
            await world.swapped.wait()
    finally:
        watch.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await watch
    assert [r.error for r in world.refusals] == ["docker info failed"]


async def test_a_project_refused_at_start_is_watched_and_its_fix_made_current() -> None:
    world = World(head=BROKEN_SHA, current=None)
    versions = ConfigVersions(world.ops(), watch=lambda: True)
    refused = Refused("acme", "fails fact.sdk.check", BROKEN_SHA, incompatible=True)
    await versions.start([], [], {"acme": "o/acme"}, [refused])

    await versions.check()
    assert world.loads == []  # the SHA refused at start is not loaded again

    world.head = NEW_SHA  # the fix lands
    await versions.check()

    assert world.current == version(NEW_SHA).version
    assert world.polling == {version(NEW_SHA).version}
    assert world.records == [("replaced", None, NEW_SHA)]  # its first version: its `incompatible` record cleared


async def test_a_project_registered_while_the_worker_runs_is_loaded_and_made_current() -> None:
    world = World(head=NEW_SHA, current=None, registry={})
    versions = ConfigVersions(world.ops(), watch=lambda: True)
    await versions.start([], [], {})  # nothing registered at start

    await versions.check()
    assert world.loads == []

    world.registry = {"acme": "o/acme"}  # `POST /api/v1/projects`
    await versions.check()

    assert world.current == version(NEW_SHA).version
    assert world.records == [("replaced", None, NEW_SHA)]


async def test_a_worker_that_only_drains_never_loads_a_new_version() -> None:
    world = World(head=NEW_SHA)
    versions = await _started(world, watch=False)

    await versions.check()

    assert world.current == version(OLD_SHA).version


async def test_the_factory_project_is_never_polled() -> None:
    world = World(head=NEW_SHA)
    heads: list[str] = []
    ops = world.ops()

    async def head(home: str) -> str:
        heads.append(home)
        return NEW_SHA

    factory = ProjectWorkflows("factory", "o/fact", FACTORY, Path(), version_id(FACTORY, "t" * 40), (FactWorkflow,))
    versions = ConfigVersions(replace(ops, head=head), watch=lambda: True)
    await versions.start([factory], [], {"factory": "o/fact"})
    world.registry = {"factory": "o/fact"}

    await versions.check()

    assert heads == []  # its new version comes only with a new generation
    assert world.loads == []


async def test_a_deleted_project_is_dropped_in_one_round_and_a_failed_removal_tried_again() -> None:
    world = World(registry={"acme": "o/acme", "beta": "o/beta"}, drop_failing=[OSError("pin held")])
    versions = ConfigVersions(world.ops(), watch=lambda: True)
    acme, acme_old, beta = version(NEW_SHA), version(OLD_SHA), version(OLD_SHA, "d" * 40, "beta")
    await versions.start([acme, beta], [acme_old])
    world.head = OLD_SHA  # acme's home moved back: a watched acme would load it

    del world.registry["acme"]  # `DELETE /api/v1/projects/acme`
    await versions.check()

    assert world.polling == {beta.version}  # acme's current and draining workers stopped, beta's serve on
    assert world.dropped == ["acme"]  # failed: tried again next round
    await versions.check()
    await versions.check()

    assert world.dropped == ["acme", "acme"]
    assert world.loads == []  # acme is no longer watched


async def test_a_project_deleted_before_a_restart_is_removed_from_what_the_worker_keeps() -> None:
    world = World(on_disk={"acme", "gone"})  # `gone`'s removal cut short by a restart, or deleted while down
    versions = await _started(world)

    await versions.check()

    assert world.dropped == ["gone"]  # acme, still registered, keeps its pins
    assert world.polling == {version(OLD_SHA).version}
