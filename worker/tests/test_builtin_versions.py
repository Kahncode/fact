"""A runner serves fact's built-ins for each project whose `project.yaml` reads, whatever becomes of its `.fact/`."""

import contextlib
from pathlib import Path

import pytest
from fact.core import generations
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.worker import builtin_versions as module
from fact.worker.builtin_versions import BuiltinVersions
from fact.worker.generation import Served
from fact.worker.generation_records import record_dropped
from fact.worker.load_errors import IncompatibleProjectError, WorkflowLoadError
from fact.worker.loader import ProjectWorkflows
from fact.worker.version_ops import VersionOps
from fact.worker.version_workers import served_pool

TREE = "e" * 40
VERSION = f"{'f' * 12}+{TREE}"
BUILTIN = ProjectWorkflows("_builtin", "", "f" * 40, Path("builtin"), VERSION, (), config_version=TREE, built_in=True)


class Stacks:
    """Stands in for Temporal workers: the versions that run, by project, or by pool for those on the pools."""

    def __init__(self, *, by_pool: bool = False) -> None:
        self.running: dict[str, ProjectWorkflows] = {}
        self._by_pool = by_pool

    def _key(self, version: ProjectWorkflows) -> str:
        return version.pool.name if self._by_pool else version.project

    async def start(self, version: ProjectWorkflows) -> None:
        assert self._key(version) not in self.running  # never two workers on one queue and build id
        self.running[self._key(version)] = version

    async def stop(self, version: ProjectWorkflows) -> None:
        del self.running[self._key(version)]

    async def reconcile(self, versions: list[ProjectWorkflows]) -> None:
        assert {self._key(v) for v in versions} == set(self.running)

    async def aclose(self) -> None:
        self.running.clear()


class World:
    """The built-ins of a runner serving `pools`, and the workers they run."""

    def __init__(self, *pools: str) -> None:
        self.pools = list(pools)
        self.projects, self.on_pools = Stacks(), Stacks(by_pool=True)
        self.builtins = BuiltinVersions(
            BUILTIN,
            self.projects,  # type: ignore[arg-type]
            self.on_pools,  # type: ignore[arg-type]
            None,  # type: ignore[arg-type]
            settings=Settings,
            pools=lambda: self.pools,
            current=lambda: False,
            record=lambda _version: None,
        )

    async def round(self, project: str, error: WorkflowLoadError | None = None, pool: str = "") -> None:
        """Load the project's version, on `pool` (none: its `project.yaml` did not read), then sync."""

        async def load(name: str, _home: str, _sha: str) -> ProjectWorkflows:
            if error is not None:
                error.pool = pool or None
                raise error
            return ProjectWorkflows(name, f"o/{name}", "a" * 40, Path(name), "v", (), pool=served_pool(pool))

        with contextlib.suppress(WorkflowLoadError):
            await self.builtins.watching(_ops(load)).load(project, f"o/{project}", "a" * 40)
        await self.builtins.sync()


def _ops(load: object) -> VersionOps:
    async def nothing(*_args: object) -> None: ...

    return VersionOps(nothing, nothing, nothing, load, nothing, nothing, nothing, nothing, nothing)  # type: ignore[arg-type]


async def test_the_builtins_serve_a_project_on_its_pools_in_its_own_deployment() -> None:
    world = World("acme/main", "other/main")

    await world.round("acme", pool="acme/main")

    served = world.projects.running["acme"]
    assert (served.project, served.task_queue) == ("acme", "builtin-acme")
    assert (served.built_in, served.version) == (True, VERSION)  # fact's version, never the project's
    assert set(world.on_pools.running) == {"acme/main"}


@pytest.mark.parametrize("pool", ["acme/main", ""], ids=["refused", "project.yaml unreadable"])
async def test_a_fact_folder_refused_since_neither_moves_nor_stops_them(pool: str) -> None:
    world = World("acme/main")
    await world.round("acme", pool="acme/main")
    before = (world.projects.running["acme"], world.on_pools.running["acme/main"])

    await world.round("acme", IncompatibleProjectError("a workflow does not import"), pool)

    after = (world.projects.running["acme"], world.on_pools.running["acme/main"])
    assert all(a is b for a, b in zip(after, before, strict=True))


async def test_a_project_is_served_once_its_project_yaml_reads_though_its_version_is_refused() -> None:
    world = World("acme/main")

    await world.round("acme", WorkflowLoadError("project.yaml does not parse"))
    assert world.projects.running == {}

    await world.round("acme", IncompatibleProjectError("a workflow does not import"), "acme/main")
    assert set(world.projects.running) == {"acme"}


async def test_a_changed_runner_pool_keeps_the_workers_of_the_pool_open_runs_are_on() -> None:
    world = World("acme/main", "acme/gpu")
    await world.round("acme", pool="acme/main")
    old = world.on_pools.running["acme/main"]

    await world.round("acme", pool="acme/gpu")

    assert set(world.on_pools.running) == {"acme/main", "acme/gpu"}
    assert world.on_pools.running["acme/main"] is old  # an open edit's workspace is on it


async def test_a_pool_joined_while_running_is_served_and_a_dropped_project_is_no_longer() -> None:
    world = World("acme/main")
    await world.round("acme", pool="acme/main")

    world.pools.append("acme/gpu")
    await world.builtins.sync()
    assert set(world.on_pools.running) == {"acme/main", "acme/gpu"}

    await world.builtins.watching(_ops(None)).drop("acme")  # type: ignore[misc]
    await world.builtins.sync()
    assert (world.projects.running, world.on_pools.running) == ({}, {})


async def test_the_factory_project_gets_no_builtins() -> None:
    world = World(f"{FACTORY_PROJECT}/local")

    await world.round(FACTORY_PROJECT, pool=f"{FACTORY_PROJECT}/local")

    assert (world.projects.running, world.on_pools.running) == ({}, {})


async def test_a_restarted_generation_serves_again_the_built_ins_it_recorded_whatever_the_project_yaml(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An older generation's open edit goes on after a reboot, though its project no longer loads."""

    async def load(*_args: object) -> ProjectWorkflows:
        return BUILTIN

    class Pools:
        settings, served = Settings(), ("acme/main", "new/main")

    class Workers:
        run = run_pool = lambda _self, _version: contextlib.nullcontext()
        clients = None

    monkeypatch.setattr(module, "load_builtin", load)
    monkeypatch.setattr(module, "WorkerStacks", lambda _start, key=None: Stacks(by_pool=key is not None))
    directory = generations.generations_dir(settings.data_dir)
    older = generations.create(directory, "f" * 40)
    refs = [ProjectRef(name="acme", home="o/acme"), ProjectRef(name="new", home="o/new")]

    async def started(served: Served) -> set[str]:
        builtins = await module.builtin_versions(settings, "f" * 40, Workers(), served, refs, pools=Pools())  # type: ignore[arg-type]
        await builtins.sync()
        return set(builtins.served)

    acme = ProjectWorkflows("acme", "o/acme", "a" * 40, Path("acme"), "v", ())
    assert await started(Served([acme], current=False, generation=older.id)) == {"acme"}
    assert generations.read(directory, older.id).versions() == [("builtin-acme", VERSION)]  # its supervisor asks it

    assert await started(Served([], current=False, generation=older.id)) == {"acme"}  # never `new`, which it never had
    record_dropped(settings, older.id, "acme")
    assert generations.read(directory, older.id).versions() == []
