"""Git, Temporal and the API as the config version manager sees them, for its tests (`config_versions.py`)."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path

from fact.sdk import Workflow, workflow
from fact.worker.bases import BaseVersion
from fact.worker.config_versions import ConfigVersions, VersionOps
from fact.worker.generation import Refused
from fact.worker.loader import IncompatibleProjectError, ProjectWorkflows, version_id
from fact.worker.refusals import Who, refusal_key

FACTORY = "f" * 40
OLD_SHA, NEW_SHA, BROKEN_SHA = "1" * 40, "2" * 40, "3" * 40


@workflow("nothing")
class Nothing(Workflow):
    async def steps(self) -> None:
        """No step: no session needs a harness."""


def version(sha: str, config: str | None = None, project: str = "acme") -> ProjectWorkflows:
    config = config or "c" + sha[1:]
    workflows = (Nothing,)  # never run here: only its presence counts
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
    serving: set[tuple[str, str]] = field(default_factory=set)  # (project, build id) whose workers run
    starts: list[tuple[str, str]] = field(default_factory=list)  # each (project, build id) whose workers were started
    start_failing: list[Exception] = field(default_factory=list)  # what the next worker starts raise, one each
    heads: dict[str, str] = field(default_factory=dict)  # a home's SHA, when not `head`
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
    head_failing: list[Exception] = field(default_factory=list)  # what the next head reads raise, one each
    resolved: list[str] = field(default_factory=list)  # the keys resolved
    swept: list[set[str]] = field(default_factory=list)  # each sweep of a previous process's refusals, its failing keys
    base_heads: dict[str, str] = field(default_factory=dict)  # a project's repository base's SHA now, if it has one
    base_failing: list[Exception] = field(default_factory=list)  # what the next base reads raise, one each
    rounds: int = 0  # rounds started

    def ops(self) -> VersionOps:
        @asynccontextmanager
        async def start(v: ProjectWorkflows) -> AsyncIterator[None]:
            self.starts.append((v.project, v.version))
            if self.start_failing:
                raise self.start_failing.pop(0)
            self.polling.add(v.version)
            self.serving.add((v.project, v.version))
            try:
                yield
            finally:
                self.polling.discard(v.version)
                self.serving.discard((v.project, v.version))

        async def tree(_v: ProjectWorkflows, sha: str) -> str:
            return self.configs.get(sha, "c" + sha[1:])

        async def load(project: str, home: str, sha: str) -> ProjectWorkflows:
            self.loads.append(sha)
            if self.failing:
                raise self.failing.pop(0)
            if sha == BROKEN_SHA:
                msg = "project acme: .fact/ fails fact.sdk.check: workflows/x.py imports temporalio"
                raise IncompatibleProjectError(msg, home_sha=sha)
            return self.on_base(replace(version(sha, self.configs.get(sha), project), home=home))

        async def make_current(v: ProjectWorkflows) -> None:
            self.current = v.version
            self.swapped.set()

        async def drained(v: ProjectWorkflows) -> bool:
            return v.version != self.current and self.pinned.get(v.version, 0) == 0

        async def refused(item: Refused) -> None:
            self.refusals.append(item)

        return VersionOps(
            start=start,
            head=self.read_head,
            tree=tree,
            load=load,
            make_current=make_current,
            drained=drained,
            refused=refused,
            replaced=lambda old, new: self.records.append(("replaced", old and old.home_sha, new.home_sha)),
            forgot=lambda v: self.records.append(("drained", v.home_sha)),
            key=lambda item: refusal_key(item, Who("pc")),
            homes=self.homes,
            drop=self.drop,
            kept=self.kept,
            resolve=self.resolve,
            sweep=self.sweep,
            base=self.read_base,
            new_round=self.new_round,
        )

    def on_base(self, loaded: ProjectWorkflows) -> ProjectWorkflows:
        """Return the version laid over its project's repository base, when it has one."""
        if (base := self.base_heads.get(loaded.project)) is None:
            return loaded
        config = f"c{loaded.home_sha[1:20]}{base[:20]}"  # the home's and the base's trees together
        pinned = BaseVersion("o/base", "main", ".fact", base, "t" + base[1:])
        return replace(loaded, version=version_id(FACTORY, config), config_version=config, base=pinned)

    async def read_base(self, project: str) -> str | None:
        if self.base_failing:
            raise self.base_failing.pop(0)
        return self.base_heads.get(project)

    def new_round(self) -> None:
        self.rounds += 1

    async def read_head(self, _project: str, home: str) -> str:
        if self.head_failing:
            raise self.head_failing.pop(0)
        return self.heads.get(home, self.head)

    async def resolve(self, key: str) -> None:
        self.resolved.append(key)

    async def sweep(self, failing: set[str]) -> None:
        self.swept.append(failing)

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
