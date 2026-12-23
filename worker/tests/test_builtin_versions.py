"""A runner serves fact's built-ins for each project whose `project.yaml` reads, whatever becomes of its `.fact/`."""

import contextlib
from pathlib import Path

from fact.core.factory_project import FACTORY_PROJECT
from fact.core.settings import Settings
from fact.worker.builtin_versions import BuiltinVersions
from fact.worker.load_errors import IncompatibleProjectError, WorkflowLoadError
from fact.worker.loader import ProjectWorkflows
from fact.worker.version_ops import VersionOps
from fact.worker.version_workers import served_pool

BUILTIN = ProjectWorkflows("_builtin", "", "f" * 40, Path("builtin"), "ffffffffffff+tree", (), built_in=True)


class Stacks:
    """Stands in for the built-ins' Temporal workers: which version runs, by project."""

    def __init__(self) -> None:
        self.running: dict[str, ProjectWorkflows] = {}

    async def start(self, version: ProjectWorkflows) -> None:
        self.running[version.project] = version

    async def stop(self, version: ProjectWorkflows) -> None:
        self.running.pop(version.project, None)

    async def reconcile(self, versions: list[ProjectWorkflows]) -> None:
        assert {v.project for v in versions} == set(self.running)

    async def aclose(self) -> None:
        self.running.clear()


def _builtins(stacks: Stacks) -> BuiltinVersions:
    return BuiltinVersions(BUILTIN, stacks, None, settings=Settings, current=lambda: False)  # type: ignore[arg-type]


def _version(project: str, pool: str) -> ProjectWorkflows:
    return ProjectWorkflows(project, f"o/{project}", "a" * 40, Path(project), "v", (), pool=served_pool(pool))


def _ops(load: object) -> VersionOps:
    async def nothing(*_args: object) -> None: ...

    return VersionOps(nothing, nothing, nothing, load, nothing, nothing, nothing, nothing, nothing)  # type: ignore[arg-type]


async def _load(builtins: BuiltinVersions, project: str, error: WorkflowLoadError | None, pool: str = "") -> None:
    async def load(name: str, _home: str, _sha: str) -> ProjectWorkflows:
        if error is not None:
            error.pool = pool or None
            raise error
        return _version(name, pool)

    with contextlib.suppress(WorkflowLoadError):
        await builtins.watching(_ops(load)).load(project, f"o/{project}", "a" * 40)


async def test_the_builtins_serve_a_project_on_its_pool_in_its_own_deployment() -> None:
    stacks = Stacks()
    builtins = _builtins(stacks)

    await _load(builtins, "acme", None, "acme/main")
    await builtins.sync({})

    served = stacks.running["acme"]
    assert (served.project, served.task_queue, served.pool.name) == ("acme", "builtin-acme", "acme/main")
    assert (served.built_in, served.version) == (True, BUILTIN.version)  # fact's version, never the project's


async def test_a_refused_fact_folder_keeps_them_served_on_the_pool_its_project_yaml_names() -> None:
    stacks = Stacks()
    builtins = _builtins(stacks)
    await _load(builtins, "acme", None, "acme/main")
    await builtins.sync({})
    first = stacks.running["acme"]

    await _load(builtins, "acme", IncompatibleProjectError("a workflow does not import"), "acme/main")
    await builtins.sync({})

    assert stacks.running["acme"] is first  # neither moved nor restarted


async def test_a_project_yaml_that_does_not_read_keeps_the_current_versions_pool_and_stops_them_without_one() -> None:
    stacks = Stacks()
    builtins = _builtins(stacks)
    current = _version("acme", "acme/main")

    await _load(builtins, "acme", WorkflowLoadError("project.yaml does not parse"))
    await builtins.sync({"acme": current})
    assert stacks.running["acme"].pool.name == "acme/main"

    await builtins.sync({})
    assert stacks.running == {}


async def test_they_move_with_the_projects_pool_and_stop_once_it_is_dropped() -> None:
    stacks = Stacks()
    builtins = _builtins(stacks)
    await _load(builtins, "acme", None, "acme/main")
    await builtins.sync({})

    await _load(builtins, "acme", None, "acme/gpu")
    await builtins.sync({})
    assert stacks.running["acme"].pool.name == "acme/gpu"

    await builtins.watching(_ops(None)).drop("acme")  # type: ignore[misc]
    await builtins.sync({})
    assert stacks.running == {}


async def test_the_factory_project_gets_no_builtins() -> None:
    stacks = Stacks()
    builtins = _builtins(stacks)

    await _load(builtins, FACTORY_PROJECT, None, f"{FACTORY_PROJECT}/local")
    await builtins.sync({})

    assert stacks.running == {}
