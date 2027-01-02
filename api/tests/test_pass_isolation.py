"""A pass over one project reads and changes that project's rows alone, but for the issues its tasks name."""

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fact.api import organizations
from fact.api.foreman.project_pass import pass_project
from fact.api.mirror.repos import project_repos
from fact.api.projects import ref_of
from fact.api.sync.budget import Deadline
from fact.core.access_models import ProjectAccess, User
from fact.core.models import Notification, Project, Run, RunOutputRow
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from issues_env import PROJECT, PROJECT_YAML, write_issues_config
from mirror_github import FakeApp, MirrorGitHub
from pass_env import id_of
from project_homes import declare_home
from scheduler_env import FakeTemporal
from sqlalchemy import event, func, select, update
from task_repo import write

LONG_AGO = datetime(2026, 11, 1, tzinfo=UTC)
OTHER_TASK = "gh:acme/other#5"


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    reset_settings()
    yield Settings()
    reset_settings()


async def _add_project(app: FastAPI, name: str, path: Path, repo: str, **values: Any) -> None:  # noqa: ANN401
    """Register an active project whose task repository, read before unless `task_repo` is None, is `repo`."""
    yaml = PROJECT_YAML.replace("name: issues", f"name: {name}").replace("acme/app", repo)
    write(path, {".fact/project.yaml": yaml})
    declare_home(name, repo, path)
    async with app.state.sessions() as session:
        organization = await organizations.ensure(session)
        row = Project(name=name, home_repo=repo, organization=organization, **({"task_repo": repo} | values))
        session.add(row)
        await session.commit()


async def _something_to_do_everywhere(app: FastAPI, name: str) -> None:
    """Leave in project `name` what each step of a pass would act on: a stale role, a slot, an answered notification."""
    async with app.state.sessions() as session:
        project = await id_of(session, name)
        user = User(supabase_id=f"ada-{name}", github_login=f"ada-{name}", created_at=LONG_AGO)
        ended = Run(workflow_id=f"{name}-ended", project_id=project, task_key=OTHER_TASK, workflow_type="standard")
        ended.status, ended.outcome, ended.holds_slot = "finished", "failed", True
        going = Run(workflow_id=f"{name}-going", project_id=project, task_key=OTHER_TASK, workflow_type="standard")
        going.status, going.created_at = "running", LONG_AGO
        session.add_all([user, ended, going])
        await session.flush()
        session.add(RunOutputRow(run_id=ended.id, key="change_set", output_type="change_set", state="open", data={}))
        session.add(ProjectAccess(user_id=user.id, project_id=project, role="member", checked_at=LONG_AGO))
        failed = Notification(project_id=project, run_id=ended.id, notification_type="run_failed", title="failed")
        failed.dedupe_key = f"{name}:failed"
        session.add(failed)
        await session.commit()


async def test_a_pass_reads_no_other_projects_tasks_runs_roles_or_notifications(app: FastAPI, tmp_path: Path) -> None:
    app.state.temporal = FakeTemporal()
    await _add_project(app, "other", tmp_path / "other", "acme/other")
    for name in ("other", PROJECT):
        await _something_to_do_everywhere(app, name)
    async with app.state.sessions() as session:
        labels = ["fact:ready", "fact:needs-human"]
        session.add(MirroredTask(key=OTHER_TASK, project="other", repo="acme/other", state="closed", labels=labels))
        await session.commit()
        other = await id_of(session, "other")
    github = MirrorGitHub()
    github.add(1, "fact:ready", "type:bug")
    read: list[object] = []

    def loaded(row: object, _context: object) -> None:
        read.append(row)

    owned = (MirroredTask, Run, ProjectAccess, Notification)
    for model in owned:
        event.listen(model, "load", loaded)
    try:
        await pass_project(app.state, FakeApp(github), Deadline(60), PROJECT)
    finally:
        for model in owned:
            event.remove(model, "load", loaded)

    owners = {getattr(row, "project_id", None) or getattr(row, "project", None) for row in read}
    assert owners - {None}  # it read its own
    assert owners & {other, "other"} == set()
    async with app.state.sessions() as session:
        kept = await session.scalar(
            select(func.count(Run.id)).where(Run.project_id == other, (Run.holds_slot) | (Run.status == "running"))
        )
        open_items = select(Notification.id).where(Notification.project_id == other, Notification.resolved_at.is_(None))
        assert (kept, len(list(await session.scalars(open_items)))) == (2, 1)
        role = await session.scalar(select(ProjectAccess).where(ProjectAccess.project_id == other))
        assert role is not None
        assert role.checked_at.replace(tzinfo=UTC) == LONG_AGO


@pytest.mark.parametrize("quiet", [True, False])
async def test_an_issue_of_another_project_is_read_only_when_a_task_waits_on_it_and_that_project_is_quiet(
    app: FastAPI,
    tmp_path: Path,
    quiet: bool,  # noqa: FBT001 - parametrized
) -> None:
    await _add_project(app, "other", tmp_path / "other", "acme/other", paused=quiet)
    app.state.temporal = FakeTemporal()
    waiting = "gh:acme/app#1"
    github = MirrorGitHub()
    github.add(1, "fact:ready", "type:bug", body=f"Depends on {OTHER_TASK.removeprefix('gh:')}\n")
    async with app.state.sessions() as session:
        for n in (5, 6):
            row = MirroredTask(key=f"gh:acme/other#{n}", project="other", repo="acme/other", state="open", labels=[])
            row.relations_synced_at = row.synced_at = LONG_AGO
            session.add(row)
        await session.commit()

    await pass_project(app.state, FakeApp(github), Deadline(60), PROJECT)

    async with app.state.sessions() as session:
        rows = {row.key: row for row in await session.scalars(select(MirroredTask))}
    assert "fact:needs-human" not in rows[waiting].labels  # a project syncs what it waits on
    unread = {key for key, row in rows.items() if row.relations_synced_at == LONG_AGO}
    assert unread == {"gh:acme/other#6"} | (set() if quiet else {OTHER_TASK})


@pytest.mark.parametrize(
    ("first_paused", "reader"), [(False, "a-first"), (True, PROJECT)], ids=["both awake", "the first quiet"]
)
async def test_one_pass_alone_reads_a_repository_two_projects_use(
    app: FastAPI,
    tmp_path: Path,
    first_paused: bool,  # noqa: FBT001 - parametrized
    reader: str,
) -> None:
    await _add_project(app, "a-first", tmp_path / "first", "acme/app", paused=first_paused)

    async with app.state.sessions() as session:
        await session.execute(update(Project).where(Project.name == PROJECT).values(task_repo="acme/app"))
        found = {}
        for project in list(await session.scalars(select(Project).order_by(Project.name))):
            synced, reads = await project_repos(session, app.state.settings, ref_of(project))
            assert synced.project_of("acme/app") == "a-first"  # whoever reads it, its tasks are the first one's
            found[project.name] = reads

    assert [name for name, reads in found.items() if reads] == [reader]


@pytest.mark.parametrize("quiet", [True, False])
@pytest.mark.parametrize("repo", ["acme/other", "acme/app"], ids=["its own repository", "a shared one"])
async def test_a_task_stays_its_projects_while_that_projects_config_was_never_read(
    app: FastAPI,
    tmp_path: Path,
    repo: str,
    quiet: bool,  # noqa: FBT001 - parametrized
) -> None:
    """Regression: an upgraded database has no `task_repo`, and the pass of another project took the task away."""
    await _add_project(app, "a-first", tmp_path / "first", repo, task_repo=None, paused=quiet)
    app.state.temporal = FakeTemporal()
    named = f"gh:{repo}#5"
    github = MirrorGitHub()
    github.add(1, "fact:ready", "type:bug", body=f"Depends on {repo}#5\nDepends on nobody/lib#3\n")
    github.add(5, "fact:ready", "type:bug", repo=repo)
    async with app.state.sessions() as session:
        row = MirroredTask(key=named, project="a-first", repo=repo, state="open", labels=["fact:ready"])
        row.relations_synced_at = row.synced_at = LONG_AGO
        session.add(row)
        await session.commit()

    await pass_project(app.state, FakeApp(github), Deadline(60), PROJECT)

    async with app.state.sessions() as session:
        rows = {row.key: row for row in await session.scalars(select(MirroredTask))}
    assert (rows[named].project, rows[named].minimal) == ("a-first", False)
    # what nobody syncs is known only once every awake project's config was read
    assert ("fact:needs-human" in github.issues[1].labels) is quiet
