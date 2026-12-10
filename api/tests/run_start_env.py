"""Shared by the `POST /api/v1/runs` tests: the factory config, a fake Temporal and request helpers."""

from http import HTTPStatus
from pathlib import Path
from typing import Any

from fact.core.activity_contract import workflow_queue
from fact.core.types import RunInput
from httpx import AsyncClient
from task_repo import PROJECT, PROJECT_YAML, write
from temporalio.client import Client


def write_config(tmp_path: Path, checkout: Path) -> Path:
    """
    `acme`'s tasks are acme/app's issues; `remote` has no checkout nor a home; `broken`'s are acme/broken's.

    `acme` runs on its own pool `local` (cap 1), `broken` on its own `other`; `remote`'s pool is unknown, its config
    never read.
    """
    broken = tmp_path / "broken"
    own = "pools:\n  - name: other\nrunner_pool: other"
    write(
        broken,
        {".fact/project.yaml": PROJECT_YAML.replace("runner_pool: local", own).replace("acme/app", "acme/broken")},
    )
    yaml = checkout / ".fact" / "project.yaml"
    capped = "pools:\n  - name: local\n    max_concurrent_runs: 1\nrunner_pool: local"
    yaml.write_text(yaml.read_text(encoding="utf-8").replace("runner_pool: local", capped), encoding="utf-8")
    config = tmp_path / "fact.yaml"
    config.write_text(
        f"data_dir: {(tmp_path / 'data').as_posix()}\n"
        "temporal:\n  ui_url: http://ui.test/\n"
        f"projects:\n  - name: {PROJECT}\n    home: acme/home\n    path: {checkout.as_posix()}\n"
        "  - name: remote\n    home: acme/remote\n"
        f"  - name: broken\n    home: acme/home\n    path: {broken.as_posix()}\n",
        encoding="utf-8",
    )
    return config


class Connection:
    """`app.state.temporal` handing out one client for every namespace, recording which namespace each call asked for."""

    address = "test"

    def __init__(self, client: Client | None) -> None:
        self._client = client
        self.namespaces: list[str | None] = []

    async def client(self, namespace: str | None = None) -> Client:
        self.namespaces.append(namespace)
        if self._client is None:
            msg = "no Temporal in this test"
            raise RuntimeError(msg)
        return self._client


class FailingClient:
    """Raise `errors` in turn from `start_workflow`, then accept."""

    def __init__(self, *errors: Exception) -> None:
        self.errors = list(errors)
        self.ids: list[str] = []
        self.inputs: list[RunInput] = []

    async def start_workflow(self, _type: str, arg: RunInput, *, id: str, task_queue: str) -> None:  # noqa: A002
        assert task_queue == workflow_queue(PROJECT)
        self.ids.append(id)
        self.inputs.append(arg)
        if self.errors:
            raise self.errors.pop(0)


async def start(client: AsyncClient, **body: Any) -> Any:  # noqa: ANN401
    return await client.post("/api/v1/runs", json={"project": PROJECT, **body})


async def finish(client: AsyncClient, run_id: str, outcome: str = "succeeded") -> None:
    update = {"status": "finished", "outcome": outcome, "started_at": "2026-11-01T00:00:00Z"}
    assert (await client.patch(f"/api/v1/runs/{run_id}", json=update)).status_code == HTTPStatus.OK
