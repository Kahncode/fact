"""Scheduled tasks in the task sync: each enabled `.fact/schedules/<name>.yaml` is a mirror row `fact:<project>/<name>`."""

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from fact.api.internal_tasks import create_internal_task
from fact.api.mirror import store
from fact.api.project_schedules import read_schedules
from fact.api.schedule_firing import wanted_schedules
from fact.api.sync.budget import Deadline
from fact.api.sync.run import sync_pass
from fact.core.enums import NotificationType
from fact.core.models import Notification, Project, Run
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.settings_sections import ProjectRef
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from mirror_github import START, FakeApp, MirrorGitHub
from scheduler_env import write_config
from sqlalchemy import select
from task_repo import PROJECT, write

KEY = f"fact:{PROJECT}/a"
SCHEDULE = """title: Nightly dependency bump
cron: "0 3 * * *"
workflow: standard
body: Bump the dependencies.
priority: high
type: chore
"""


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, checkout)))
    reset_settings()
    yield Settings()
    reset_settings()


async def _row(app: FastAPI) -> MirroredTask | None:
    await sync_pass(app.state.settings, app.state.sessions, None, Deadline(60))
    async with app.state.sessions() as session:
        return await store.find(session, KEY)


async def test_a_schedule_file_is_mirrored_with_its_fields(app: FastAPI, checkout: Path) -> None:
    write(checkout, {".fact/schedules/a.yaml": SCHEDULE})

    row = await _row(app)

    assert row is not None
    got = (row.project, row.title, row.priority, row.work_type, row.cron, row.workflow, row.body, row.state)
    assert got == (
        PROJECT,
        "Nightly dependency bump",
        "high",
        "chore",
        "0 3 * * *",
        "standard",
        "Bump the dependencies.",
        "open",
    )
    assert row.source_path == ".fact/schedules/a.yaml"
    assert row.due_since is None


async def test_labels_survive_a_pass_the_off_switch_included(app: FastAPI, checkout: Path) -> None:
    write(checkout, {".fact/schedules/a.yaml": SCHEDULE})
    await _row(app)
    async with app.state.sessions() as session:
        row = await store.find(session, KEY)
        assert row is not None
        row.labels = ["fact:planned", "fact:needs-human"]  # switched off by a person, and held
        await session.commit()

    row = await _row(app)

    assert row is not None
    assert row.labels == ["fact:planned", "fact:needs-human"]


@pytest.mark.parametrize("change", ["delete", "disable"])
async def test_a_file_gone_or_disabled_closes_a_row_its_runs_reference_and_releases_it(
    app: FastAPI, checkout: Path, change: str
) -> None:
    path = checkout / ".fact/schedules/a.yaml"
    write(checkout, {".fact/schedules/a.yaml": SCHEDULE})
    row = await _row(app)
    assert row is not None
    async with app.state.sessions() as session:
        project_id = await session.scalar(select(Project.id).where(Project.name == PROJECT))
        session.add(
            Run(
                id="r1",
                workflow_id="run-fact-acme-a-1",
                project_id=project_id,
                task_key=KEY,
                task_id=row.id,
                workflow_type="standard",
            )
        )
        session.add(
            Notification(task_key=KEY, notification_type=NotificationType.TASK_HELD, title="held", dedupe_key="held")
        )
        await session.commit()

    if change == "delete":
        path.unlink()
    else:
        path.write_text(SCHEDULE + "enabled: false\n", encoding="utf-8")

    gone = await _row(app)  # a run references it: kept, closed, never unlinked
    assert gone is not None
    assert (gone.state, gone.close_reason) == ("closed", "deleted")
    async with app.state.sessions() as session:
        run = await session.get(Run, "r1")
        assert run is not None
        assert (run.task_key, run.task_id) == (KEY, gone.id)
        held = await session.scalar(select(Notification).where(Notification.dedupe_key == "held"))
        assert held is not None
        assert held.resolved_at is not None
        assert not any(
            (await wanted_schedules(session)).values()
        )  # a kept row has no Temporal Schedule: it never fires again
    assert gone.due_since is None


async def test_a_kept_row_whose_file_comes_back_is_open_without_a_closing_time(app: FastAPI, checkout: Path) -> None:
    write(checkout, {".fact/schedules/a.yaml": SCHEDULE})
    await _row(app)
    async with app.state.sessions() as session:
        row = await store.find(session, KEY)
        assert row is not None
        row.close("deleted", START)  # as its file gone leaves a row a run references
        await session.commit()

    row = await _row(app)

    assert row is not None
    assert (row.state, row.close_reason, row.closed_at) == ("open", None, None)


async def test_an_invalid_file_keeps_its_row(app: FastAPI, checkout: Path) -> None:
    write(checkout, {".fact/schedules/a.yaml": SCHEDULE})
    await _row(app)

    write(checkout, {".fact/schedules/a.yaml": "title: no cron\n"})

    row = await _row(app)
    assert row is not None
    assert row.cron == "0 3 * * *"


async def test_a_file_whose_name_makes_no_key_is_skipped(app: FastAPI, checkout: Path) -> None:
    write(checkout, {".fact/schedules/a.yaml": SCHEDULE, ".fact/schedules/my nightly.yaml": SCHEDULE})

    await _row(app)

    async with app.state.sessions() as session:
        keys = await session.scalars(select(MirroredTask.key).where(MirroredTask.cron.is_not(None)))
        assert list(keys) == [KEY]


async def test_a_file_whose_name_a_created_task_holds_is_skipped(app: FastAPI, checkout: Path) -> None:
    async with app.state.sessions() as session:
        await create_internal_task(session, PROJECT, "a", title="Created", body="Its body.", work_type="chore")
    write(checkout, {".fact/schedules/a.yaml": SCHEDULE})

    row = await _row(app)  # the pass would fail on the duplicate key if it wrote one

    assert row is not None
    assert (row.title, row.cron, row.body) == ("Created", None, "Its body.")


class HomeSchedules(MirrorGitHub):
    """Serves the home's `.fact/schedules/` folder, or 404 for it when `files` is None."""

    files: dict[str, str] | None = None

    def handle(self, request: httpx.Request) -> httpx.Response:
        folder = "/repos/acme/remote/contents/.fact/schedules"
        path = request.url.path
        self.requests.append((request.method, path, 200))
        if self.files is None:
            return httpx.Response(404, json={"message": "Not Found"})
        if path == folder:
            return httpx.Response(
                200, json=[{"name": n, "type": "file"} for n in self.files] + [{"name": "x", "type": "dir"}]
            )
        return httpx.Response(200, text=self.files[path.removeprefix(folder + "/")])


REMOTE = ProjectRef(name="remote", home="acme/remote")


async def test_a_project_without_a_checkout_reads_its_home() -> None:
    github = HomeSchedules()
    github.files = {"a.yaml": SCHEDULE, "notes.md": "not a schedule"}

    files = await read_schedules(REMOTE, FakeApp(github))

    assert [(f.name, f.path, f.config is not None) for f in files] == [("a", ".fact/schedules/a.yaml", True)]


async def test_a_home_without_a_schedules_folder_has_none() -> None:
    assert await read_schedules(REMOTE, FakeApp(HomeSchedules())) == []
