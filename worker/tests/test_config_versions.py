"""The worker loads a project's new `.fact/` version beside the old one, drains the old one, and refuses a broken one."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

from fact.worker.config_versions import ConfigVersions, VersionOps
from fact.worker.generation import Refused
from fact.worker.loader import IncompatibleProjectError, ProjectWorkflows, version_id

FACTORY = "f" * 40
OLD_SHA, NEW_SHA, BROKEN_SHA = "1" * 40, "2" * 40, "3" * 40


def version(sha: str, config: str | None = None) -> ProjectWorkflows:
    config = config or "c" + sha[1:]
    return ProjectWorkflows("acme", "o/acme", sha, Path(sha), version_id(FACTORY, config), (), config_version=config)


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

    def ops(self) -> VersionOps:
        @asynccontextmanager
        async def start(v: ProjectWorkflows) -> AsyncIterator[None]:
            self.polling.add(v.version)
            try:
                yield
            finally:
                self.polling.discard(v.version)

        async def head(_v: ProjectWorkflows) -> str:
            return self.head

        async def load(_v: ProjectWorkflows, sha: str) -> ProjectWorkflows:
            if sha == BROKEN_SHA:
                msg = "project acme: .fact/ fails fact.sdk.check: workflows/x.py imports temporalio"
                raise IncompatibleProjectError(msg, home_sha=sha)
            return version(sha, self.configs.get(sha))

        async def make_current(v: ProjectWorkflows) -> None:
            self.current = v.version

        async def drained(v: ProjectWorkflows) -> bool:
            return v.version != self.current and self.pinned.get(v.version, 0) == 0

        async def refused(item: Refused) -> None:
            self.refusals.append(item)

        return VersionOps(
            start=start,
            head=head,
            load=load,
            make_current=make_current,
            drained=drained,
            refused=refused,
            replaced=lambda old, new: self.records.append(("replaced", old.home_sha, new.home_sha)),
            forgot=lambda v: self.records.append(("drained", v.home_sha)),
        )


async def _started(world: World, *, watch: bool = True) -> ConfigVersions:
    versions = ConfigVersions(world.ops(), watch=watch)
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


async def test_a_commit_outside_fact_keeps_the_version() -> None:
    world = World(configs={NEW_SHA: version(OLD_SHA).config_version})
    versions = await _started(world)
    world.head = NEW_SHA

    await versions.check()

    assert world.current == version(OLD_SHA).version
    assert world.records == []


async def test_a_worker_that_only_drains_never_loads_a_new_version() -> None:
    world = World(head=NEW_SHA)
    versions = await _started(world, watch=False)

    await versions.check()

    assert world.current == version(OLD_SHA).version
