"""
A project's workflows and control activities run on its runners, in its namespace; the control worker keeps `_factory`.

The Temporal test needs the dev server (the `temporal` CLI on PATH, or the sandbox image's): the time-skipping test
server has no Worker Deployment Versioning. It runs a run, the swap a `.fact/` change makes and a run on the new version;
how the old version then drains and stops is asserted on fakes (`test_config_versions.py`, the generation's record of it
in `test_generation.py`), never by waiting on Temporal.
"""

import uuid
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
import temporal_server
from fact.core.activity_contract import WRITE_HANDOFF
from fact.core.activity_inputs import HandoffInput
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.core.temporal_namespaces import project_namespace
from fact.core.types import RunInput, RunResult, Task
from fact.worker import version_workers
from fact.worker.config_versions import ConfigVersions
from fact.worker.generation import Served, make_current
from fact.worker.loader import ProjectWorkflows, load_project
from fact.worker.namespaces import TemporalClients
from fact.worker.process import version_ops
from fact.worker.registry import FactoryRegistry, StaticRegistry
from fact.worker.runner_config import checked_settings
from fact.worker.version_activities import ControlCredentials
from fact.worker.version_workers import Machine, VersionWorkers
from home_repo import HOME, HomeRepo
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from test_pinned_run import TEMPORAL, Build

FACTORY = "d" * 40
DEV_SERVER = TEMPORAL or temporal_server.existing(temporal_server.DEV_SERVER)
QUICK = """
from fact.sdk import Workflow
from fact.sdk import workflow as fact_workflow


@fact_workflow("quick")
class Quick(Workflow):
    async def steps(self) -> None:
        return None
"""


class Version(Build):
    """A version's control activities, recording the build each ran on, with the handoff every run end writes."""

    def activities(self) -> list:
        @activity.defn(name=WRITE_HANDOFF)
        async def write_handoff(note: HandoffInput) -> str:  # noqa: ARG001
            self._record(WRITE_HANDOFF, self.name)
            return ""

        return [*super().activities(), write_handoff]


@dataclass(frozen=True)
class Clones:
    """The runner's `LocalRunner` as the loader and the version workers use it: its clone URLs."""

    bare: Path

    def remote_url(self, _home: str) -> str:
        return str(self.bare)


def _api(request: httpx.Request) -> httpx.Response:
    """Answer as the API: record a version's repositories, resolve refusals, take notifications."""
    return httpx.Response(200 if request.method == "PUT" else 204, json={"repositories": []})


async def test_the_control_worker_serves_no_project_but_the_factorys() -> None:
    refs = [ProjectRef(name="acme", home=HOME), ProjectRef(name=FACTORY_PROJECT, home="Kahncode/fact")]
    registry = FactoryRegistry(StaticRegistry(refs))
    acme = ProjectWorkflows("acme", HOME, "a" * 40, Path(), "v1", (), config_version="c")
    control = VersionWorkers(None, Settings(), None, None, None)  # type: ignore[arg-type] - never reached

    assert [r.name for r in await registry.projects()] == [FACTORY_PROJECT]
    assert await registry.get("acme") is None
    assert control._workers(acme) == []  # noqa: SLF001 - no `wf-acme` worker, nor its control activities


def test_a_runner_holding_the_app_key_or_the_service_token_does_not_start() -> None:
    clean = Settings(github_app_private_key_path=Path("app.pem"))

    assert checked_settings(clean, {}).github_app_private_key_path is None  # a path it never reads: dropped
    for settings, environ in [
        (Settings(service_token="s"), {}),  # noqa: S106 - a test value
        (Settings(github_app_private_key="-----BEGIN"), {}),
        (clean, {"FACT_GITHUB_APP_PRIVATE_KEY_PATH": "/keys/app.pem"}),
        (clean, {"FACT_SERVICE_TOKEN": "s"}),
    ]:
        with pytest.raises(ValueError, match="holds no GitHub App key and no service token"):
            checked_settings(settings, environ)


@pytest.mark.skipif(DEV_SERVER is None, reason="no Temporal dev server")
@pytest.mark.usefixtures("runs_local")
async def test_a_runner_serves_its_projects_runs_and_follows_its_fact_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = f"iso-{uuid.uuid4().hex[:8]}"
    repo = HomeRepo(tmp_path)
    repo.push({".fact/workflows/quick.py": QUICK})
    builds: dict[str, Version] = {}

    def activities(*args: object, **_kwargs: object) -> list:  # the version's control activities, by its build
        version: ProjectWorkflows = args[4]  # type: ignore[assignment]
        return builds.setdefault(version.version, Version(version.version)).activities()

    monkeypatch.setattr(version_workers, "factory_activities", activities)
    settings = Settings(data_dir=tmp_path / "data")
    clones = Clones(repo.bare)
    first = await load_project(project, HOME, clones.remote_url, settings.pinned_dir, FACTORY, settings=settings)
    env_cm = await temporal_server.start_local(
        data_converter=pydantic_data_converter, dev_server_existing_path=DEV_SERVER
    )
    async with env_cm as env, httpx.AsyncClient(transport=httpx.MockTransport(_api)) as http:
        clients = TemporalClients(env.client, settings.temporal)
        workers = VersionWorkers(
            clients,
            settings,
            http,
            clones,
            None,
            Machine("pc", {}),
            control=ControlCredentials(http, None),  # type: ignore[arg-type]
        )
        served = Served([first], current=True)
        registry = StaticRegistry([ProjectRef(name=project, home=HOME)])
        versions = ConfigVersions(version_ops(workers, served, FACTORY, registry), watch=lambda: True)
        try:
            await versions.start([first], [], {project: HOME})
            await make_current(clients, served)
            client = clients.of(project)
            assert client.namespace == project_namespace(settings.temporal, project)

            async def run(run_id: str) -> RunResult:
                task = Task(key=f"gh:acme/widget#{run_id[-1]}", id=run_id, title=run_id)
                return await client.execute_workflow(
                    "quick",
                    RunInput(run_id=run_id, project=project, task=task),
                    id=f"{run_id}-{project}",
                    task_queue=first.task_queue,
                    result_type=RunResult,
                )

            await run("r-1")
            repo.push({".fact/workflows/quick.py": QUICK + "\n# a new version\n"})  # a `.fact/` change
            await versions.check()  # the runner's config round
            second = versions.current[project]
            assert second.version != first.version
            assert first.version in versions.draining
            await run("r-2")  # its drainage is `ConfigVersions`' (`test_config_versions.py`), on fakes
        finally:
            await versions.aclose()

    assert {build for _, build in builds[first.version].ran} == {first.version}  # r-1, before the change
    assert {build for _, build in builds[second.version].ran} == {second.version}  # r-2, on the new version
