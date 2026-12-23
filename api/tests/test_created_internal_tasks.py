"""
An internal task fact creates: in the mirror with its body, started like any task, on its own project's repositories.

Project `acme` owns the task, whose run clones `acme`'s home `acme/home`. Temporal is a fake that records each start's
input.
"""

from collections.abc import Iterator
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api.internal_tasks import InternalTaskExistsError, create_internal_task
from fact.api.mirror import store
from fact.api.mirror.internal import internal_source
from fact.core.artifacts import handoff_key
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from run_start_env import Connection, FailingClient, finish, start
from scheduler_env import connect_runner
from task_repo import PROJECT

KEY = f"fact:{PROJECT}/onboard-widget"
BODY = "Onboard widget.\n\n## Acceptance criteria\n\n- [ ] its config is merged\n"
BRANCH = "fact/fact-acme-onboard-widget"


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    config = tmp_path / "fact.yaml"
    config.write_text(
        f"data_dir: {(tmp_path / 'data').as_posix()}\n"
        "temporal:\n  ui_url: http://ui.test/\n"
        "pools:\n  - name: local\n"
        f"projects:\n  - name: {PROJECT}\n    home: acme/home\n    path: {checkout.as_posix()}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv(CONFIG_VAR, str(config))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def created(app: FastAPI) -> None:
    async with app.state.sessions() as session:
        await create_internal_task(
            session, PROJECT, "onboard-widget", title="Onboard widget", body=BODY, work_type="chore"
        )


@pytest.mark.usefixtures("created")
async def test_its_runs_clone_its_projects_repositories_and_share_a_branch_and_the_handoff_note(
    app: FastAPI, client: AsyncClient
) -> None:
    async with app.state.sessions() as session:
        row = await store.find(session, KEY)
        assert row is not None
        assert (row.body, row.state) == (BODY, "open")
        row.labels = ["type:chore", "fact:needs-review"]  # set on its row, as the worker's label writes do
        await session.commit()
    fake = FailingClient()
    app.state.temporal = Connection(fake)  # type: ignore[arg-type]

    await connect_runner(app.state)
    first = await start(client, task_key=KEY, scheduled=True)  # ready on creation: the scheduler may start it

    assert first.status_code == HTTPStatus.CREATED, first.text
    spec = fake.inputs[0]
    assert (spec.project, spec.home_repo, spec.built_in) == (PROJECT, "acme/home", False)
    assert [(r.full_name, r.branch) for r in spec.repos] == [("acme/home", BRANCH)]
    assert spec.task.acceptance_criteria == ["its config is merged"]
    assert spec.task.labels == ["type:chore", "fact:needs-review"]

    await connect_runner(app.state, free=0)  # none free: no run starts by itself once this one ends
    await finish(client, first.json()["run_id"], "stopped")
    app.state.artifacts.put_bytes(handoff_key(first.json()["run_id"]), b"## Handoff\n")
    second = await start(client, task_key=KEY)

    assert second.status_code == HTTPStatus.CREATED, second.text
    assert [r.branch for r in fake.inputs[1].repos] == [BRANCH]
    assert fake.inputs[1].handoff_ref == handoff_key(first.json()["run_id"])
    assert fake.inputs[1].task.labels == ["type:chore", "fact:needs-review"]  # a resumed run reads them again


@pytest.mark.usefixtures("created")
async def test_close_closes_its_row_and_no_run_starts_after(app: FastAPI, client: AsyncClient) -> None:
    app.state.temporal = Connection(FailingClient())  # type: ignore[arg-type]
    async with app.state.sessions() as session:
        source = internal_source(session)
        assert not await source.is_closed(KEY)
        await source.close(KEY, "not_planned")
        await session.commit()
        assert await source.is_closed(KEY)
        row = await store.find(session, KEY)
        assert row is not None
        assert (row.state, row.close_reason) == ("closed", "not_planned")

    refused = await start(client, task_key=KEY)

    assert refused.status_code == HTTPStatus.CONFLICT, refused.text


@pytest.mark.parametrize(("cron", "state"), [(None, "closed"), ("0 3 * * *", "open")])
async def test_a_merged_end_closes_a_created_task_and_leaves_a_scheduled_one_open(
    app: FastAPI, client: AsyncClient, cron: str | None, state: str
) -> None:
    key = f"fact:{PROJECT}/nightly"
    async with app.state.sessions() as session:
        row = await create_internal_task(session, PROJECT, "nightly", title="Nightly", body="", work_type="chore")
        row.cron = cron  # a cron is what the task sync writes for a schedule file
        await session.commit()

    closed = await client.post(f"/api/v1/tasks/{key}/close", json={})  # a merged run end, from the worker

    assert closed.status_code == HTTPStatus.OK, closed.text
    assert closed.json()["state"] == state


async def test_a_scheduled_task_runs_its_projects_own_workflow_though_it_is_named_as_a_built_in(
    app: FastAPI, client: AsyncClient
) -> None:
    async with app.state.sessions() as session:
        row = await create_internal_task(
            session, PROJECT, "nightly", title="Nightly", body="", work_type="chore", workflow="analyze"
        )
        row.cron = "0 3 * * *"  # what the task sync writes for a schedule file
        await session.commit()
    fake = FailingClient()  # it refuses any queue but the project's own workflows'
    app.state.temporal = Connection(fake)  # type: ignore[arg-type]

    started = await start(client, task_key=f"fact:{PROJECT}/nightly")

    assert started.status_code == HTTPStatus.CREATED, started.text
    assert fake.inputs[0].built_in is False


@pytest.mark.usefixtures("created")
async def test_a_key_already_taken_is_refused(app: FastAPI) -> None:
    async with app.state.sessions() as session:
        with pytest.raises(InternalTaskExistsError):
            await create_internal_task(session, PROJECT, "Onboard-Widget", title="t", body="", work_type="chore")
