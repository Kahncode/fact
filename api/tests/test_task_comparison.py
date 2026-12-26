"""The daily comparison of a repository's open tasks with the mirror's: what it corrects, keeps, logs and never writes."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fact.api.project_home import HomeError
from fact.api.sync.budget import Deadline
from fact.api.sync.run import SyncReport
from fact.core.models import Project, Run
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.task_mirror_models import MirroredTask, TaskCursor
from fastapi import FastAPI
from httpx import AsyncClient
from issues_env import PROJECT, write_issues_config
from mirror_github import REPO, FakeApp, MirrorGitHub
from mirror_rows import ask_comparison, load, set_cursor, to_read
from pass_env import sync_pass
from sqlalchemy import delete, event, select
from structlog.testing import capture_logs

READY = "fact:ready"


def key(n: int) -> str:
    return f"gh:{REPO}#{n}"


@pytest.fixture
def github() -> MirrorGitHub:
    return MirrorGitHub()


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    reset_settings()
    yield Settings()
    reset_settings()


async def _pass(app: FastAPI, github: MirrorGitHub, box: Deadline | None = None) -> SyncReport:
    return await sync_pass(app.state.settings, app.state.sessions, FakeApp(github), box or Deadline(60))  # type: ignore[arg-type]


async def _compared(app: FastAPI, github: MirrorGitHub) -> dict[str, list[str]]:
    """Run a pass with its comparison due; return the fields it logged as corrected, by task."""
    await ask_comparison(app)
    with capture_logs() as logs:
        await _pass(app, github)
    return {log["task_key"].lower(): log["fields"] for log in logs if log["event"] == "task_sync_corrected"}


async def _rows(app: FastAPI) -> dict[str, MirroredTask]:
    async with app.state.sessions() as session:
        return await load(session)


async def _cursor(app: FastAPI) -> TaskCursor:
    async with app.state.sessions() as session:
        found = await session.get(TaskCursor, REPO)
        assert found is not None
        return found


async def test_what_no_change_shows_is_corrected_and_logged_with_its_fields(app: FastAPI, github: MirrorGitHub) -> None:
    for n in range(1, 9):
        github.add(n, READY)
    await _pass(app, github)
    async with app.state.sessions() as session:
        await session.execute(delete(MirroredTask).where(MirroredTask.key == key(1)))  # a backup lost it
        await session.commit()
    github.issues[2].blocked_by = [8]  # none of these moves `updated_at`, or their webhooks and changes were lost
    github.issues[4].parent = 3
    github.issues[5].state = "closed"
    github.issues[6].labels = ["bug"]
    del github.issues[7]

    corrected = await _compared(app, github)

    rows = await _rows(app)
    assert set(rows) == {key(n) for n in (1, 2, 3, 4, 5, 8)}
    assert rows[key(2)].waiting_on == [key(8)]
    assert (rows[key(3)].sub_issues, rows[key(4)].parent) == ([key(4)], key(3))
    assert rows[key(5)].state == "closed"
    assert corrected[key(1)] == ["missing"]
    assert (corrected[key(2)], corrected[key(3)], corrected[key(4)]) == (["blockers"], ["sub_issues"], ["parent"])
    assert "state" in corrected[key(5)]
    assert "labels" in corrected[key(6)]
    assert corrected[key(7)] == ["deleted"]
    assert set(corrected) == {key(n) for n in range(1, 8)}


async def test_an_issue_moved_to_another_repository_leaves_the_mirror(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(1, READY)
    github.add(2, READY)
    await _pass(app, github)
    del github.issues[2]
    real = github.node
    moved = {"number": 7, "repository": {"nameWithOwner": "acme/elsewhere"}}
    kept = real(1)
    assert kept is not None
    github.node = lambda n: {**kept, "id": "I_2", **moved} if n == 2 else real(n)  # type: ignore[method-assign]  # noqa: PLR2004

    assert await _compared(app, github) == {key(2): ["transferred"]}

    assert set(await _rows(app)) == {key(1)}


async def test_a_task_gone_at_github_stays_closed_while_a_run_references_it(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(1, READY)
    await _pass(app, github)
    async with app.state.sessions() as session:
        row = (await load(session))[key(1)]
        project_id = await session.scalar(select(Project.id).where(Project.name == PROJECT))
        session.add(
            Run(workflow_id="wf-1", project_id=project_id, task_key=key(1), workflow_type="std", task_id=row.id)
        )
        await session.commit()
    del github.issues[1]

    await _compared(app, github)

    row = (await _rows(app))[key(1)]
    assert (row.state, row.close_reason) == ("closed", "deleted")
    async with app.state.sessions() as session:
        run = await session.scalar(select(Run).where(Run.task_key == key(1)))
    assert run is not None
    assert run.task_id == row.id


async def test_a_comparison_that_finds_nothing_writes_no_task(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(1, READY, body="Do it.")
    github.add(2, READY, parent=1, blocked_by=[3], body="Depends on #4\n")
    github.add(3, "bug")
    github.add(4, READY)
    await _pass(app, github)
    just = datetime.now(UTC)
    async with app.state.sessions() as session:  # read within the second of its last edit, as after a webhook
        row = (await load(session))[key(1)]
        row.synced_at = row.updated_at
        await session.commit()
    written: list[str] = []

    def record(_conn: object, cursor: Any, statement: str, *_: object) -> None:  # noqa: ANN401
        if statement.startswith(("INSERT", "UPDATE", "DELETE")) and cursor.rowcount > 0:
            written.append(statement)

    engine = app.state.sessions.kw["bind"].sync_engine
    event.listen(engine, "after_cursor_execute", record)
    try:
        assert await _compared(app, github) == {}
    finally:
        event.remove(engine, "after_cursor_execute", record)

    assert (await _cursor(app)).compared_at >= just  # type: ignore[operator]
    assert [s for s in written if " tasks " in s or "task_links" in s or "tasks_to_read" in s] == []


async def test_a_comparison_is_due_once_a_day(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(1, READY)
    await _pass(app, github)
    github.compared.clear()

    await set_cursor(app, compared_at=datetime.now(UTC) - timedelta(hours=23))
    await _pass(app, github)
    assert github.compared == []

    await set_cursor(app, compared_at=datetime.now(UTC) - timedelta(hours=25))
    await _pass(app, github)
    assert github.compared == [1]


async def test_a_comparison_goes_on_over_passes_and_still_finds_what_github_no_longer_lists(
    app: FastAPI, github: MirrorGitHub
) -> None:
    for n in range(1, 7):
        github.add(n, READY)
    await _pass(app, github)
    github.page_size = 2
    github.issues[2].state = "closed"  # in the first page's span
    github.issues[6].state = "closed"  # after the last issue listed
    github.compared.clear()
    await ask_comparison(app)
    pages = [0]

    async def one_page() -> SyncReport:
        pages[0] = len(github.compared)
        return await _pass(app, github, Deadline(1, clock=lambda: float(len(github.compared) > pages[0])))

    report = await one_page()
    assert (report.finished, github.compared) == (False, [1, 3])
    assert await to_read(app) == {key(2)}

    await _pass(app, github)

    assert github.compared == [1, 3, 4, 5]
    states = {k: row.state for k, row in (await _rows(app)).items()}
    assert {k for k, state in states.items() if state == "closed"} == {key(2), key(6)}


async def test_an_issue_read_since_the_page_was_asked_for_keeps_what_was_read(
    app: FastAPI, github: MirrorGitHub
) -> None:
    github.add(1, READY)
    github.add(2, READY)
    await _pass(app, github)
    real = github._open_page  # noqa: SLF001

    def page(labels: list[str], after: str | None) -> dict[str, Any]:
        github.issues[1].blocked_by = []
        return real(labels, after)

    github._open_page = page  # type: ignore[method-assign]  # noqa: SLF001 - GitHub's answer has no link
    async with app.state.sessions() as session:  # a webhook's read of a link added since, saved before the page is
        row = (await load(session))[key(1)]
        row.blockers, row.synced_at = [key(2)], datetime.now(UTC) + timedelta(minutes=1)
        await session.commit()

    await _compared(app, github)

    assert (await _rows(app))[key(1)].blockers == [key(2)]


async def test_a_repository_the_token_cannot_see_does_not_read_as_its_issues_gone(
    app: FastAPI, github: MirrorGitHub
) -> None:
    github.add(1, READY)
    await _pass(app, github)
    handle = github.handle

    def handle_without_repository(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/graphql":
            return httpx.Response(200, json={"data": {"repository": None}})
        return handle(request)

    github.handle = handle_without_repository  # type: ignore[method-assign]
    await ask_comparison(app)

    assert (await _pass(app, github)).compared == []
    assert (await _rows(app))[key(1)].state == "open"


async def test_an_admin_asks_for_a_comparison_now(app: FastAPI, client: AsyncClient, github: MirrorGitHub) -> None:
    github.add(1, READY)
    await _pass(app, github)
    github.compared.clear()

    response = await client.post(f"/api/v1/projects/{PROJECT}/task-comparison")
    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json() == {"repo": REPO}

    await _pass(app, github)
    assert github.compared == [1]


@pytest.mark.parametrize(
    ("config", "code"),
    [
        (HomeError("cannot read .fact/project.yaml"), HTTPStatus.BAD_GATEWAY),
        (SimpleNamespace(task_source=None), HTTPStatus.UNPROCESSABLE_ENTITY),
    ],
    ids=["unreadable-config", "no-task-repository"],
)
async def test_a_comparison_is_refused_when_the_project_has_no_task_repository(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch, config: object, code: HTTPStatus
) -> None:
    async def project_settings(*_args: object, **_kwargs: object) -> object:
        if isinstance(config, Exception):
            raise config
        return config

    monkeypatch.setattr("fact.api.routers.project_task_sync.project_settings", project_settings)

    response = await client.post(f"/api/v1/projects/{PROJECT}/task-comparison")

    assert response.status_code == code, response.text
    async with app.state.sessions() as session:
        assert await session.get(TaskCursor, REPO) is None  # nothing was marked


async def test_a_comparison_of_an_unknown_project_is_not_found(client: AsyncClient) -> None:
    response = await client.post("/api/v1/projects/nobody/task-comparison")

    assert response.status_code == HTTPStatus.NOT_FOUND
