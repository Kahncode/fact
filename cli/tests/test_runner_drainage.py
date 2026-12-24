"""
A runner whose Temporal connection uses a JWT asks the API which older versions need a worker, and stops the others.

The API stands in as a fake answering from the versions it is told are in use; which versions it names is
`api/tests/test_runner_versions.py`'s.
"""

import json
from functools import partial
from pathlib import Path

import httpx
import pytest
from fact.cli import drainage
from fact.cli.drainage import Version
from fact.cli.generations import CHECK_INTERVAL_S, Generations
from fact.cli.processes import RunDir
from fact.cli.supervisor import Changes
from fact.cli.use import factory_checkout
from fact.core import generations
from fact.core.activity_contract import workflow_queue
from fact.core.generations import Generation, worker_name
from fact.core.settings import Settings
from follow_fakes import worker_spec

OLD, GONE, NEW = "a" * 40, "b" * 40, "c" * 40
HOME = "d" * 40
HEADERS = {"Authorization": "Bearer pool-token"}


class Api:
    """The API's answer: the versions asked about that are in `in_use`; 503 while it is None (Temporal down)."""

    def __init__(self) -> None:
        self.in_use: set[Version] | None = set()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == HEADERS["Authorization"]
        if self.in_use is None:
            return httpx.Response(503, json={"detail": "cannot ask Temporal: down"})
        asked = json.loads(request.content)["versions"]
        return httpx.Response(
            200, json={"in_use": [v for v in asked if (v["deployment"], v["build_id"]) in self.in_use]}
        )


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> Api:
    fake, client = Api(), httpx.Client
    monkeypatch.setattr(drainage.httpx, "Client", lambda **kw: client(**kw, transport=httpx.MockTransport(fake)))
    return fake


def _generation(settings: Settings, factory: str, project: str) -> Generation:
    """Record a generation of `factory` serving `project`, as a runner's worker does."""
    directory = generations.generations_dir(settings.data_dir)
    created = generations.create(directory, factory)
    projects = {project: HOME}
    recorded = Generation(created.id, factory, projects, dict(projects))
    generations.write(directory, recorded)
    generations.mark_started(directory, recorded.id)
    factory_checkout(settings, factory).mkdir(parents=True, exist_ok=True)
    return recorded


def _version(generation: Generation, project: str) -> Version:
    build = generation.build_id(project)
    assert build is not None
    return workflow_queue(project), build


def test_a_runner_with_a_jwt_stops_each_older_generation_none_of_whose_versions_needs_a_worker(
    settings: Settings, api: Api, tmp_path: Path
) -> None:
    runner = settings.model_copy(update={"temporal": settings.temporal.model_copy(update={"jwt": True})})
    old = _generation(runner, OLD, "acme")
    gone = _generation(runner, GONE, "gone")  # another project's, whose last run ends first
    _generation(runner, NEW, "acme")
    (runner.pinned_dir / "current").write_text(f"{NEW}\n", encoding="utf-8")
    clock, logs = [0.0], []
    manager = Generations(
        runner,
        worker_spec=lambda checkout, g: worker_spec(checkout.name, g.id),
        api_spec=None,
        in_use=partial(drainage.versions_in_use, runner, headers=HEADERS),
        ready=lambda checkout: checkout.is_dir(),
        log=logs.append,
        clock=lambda: clock[0],
    )
    manager.initial(factory_checkout(runner, NEW), RunDir(tmp_path / "run"))

    def tick() -> Changes | None:
        clock[0] += CHECK_INTERVAL_S
        return manager()

    api.in_use = {_version(old, "acme"), _version(gone, "gone")}  # a run on each after a reboot
    started = tick()
    assert started is not None
    assert {s.name for s in started.start} == {worker_name(old), worker_name(gone)}

    api.in_use = None  # the API cannot ask Temporal: nothing stops, and why is logged once
    assert (tick(), tick()) == (None, None)
    assert len([line for line in logs if "503" in line]) == 1

    api.in_use = {_version(old, "acme")}
    assert tick() == Changes(stop=(worker_name(gone),))

    api.in_use = set()
    assert tick() == Changes(stop=(worker_name(old),))
