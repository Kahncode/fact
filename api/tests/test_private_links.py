"""Links into other private repositories: followed where a project syncs the repository, held where GitHub hides them."""

from collections.abc import Iterator
from pathlib import Path
from typing import Literal

import pytest
from fact.api.candidates import ready_tasks
from fact.api.mirror.issue import from_graphql
from fact.api.mirror.repos import SyncedRepos
from fact.api.run_start_search import find_task
from fact.api.sync.budget import Budgets, Deadline, SyncContext
from fact.api.sync.compare import compare_repo
from fact.api.sync.run import SyncReport
from fact.api.task_ref import TaskCheck
from fact.core.github import app as github_app
from fact.core.scheduler import Hold, ReadyTask
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.task_mirror_models import TaskCursor
from fastapi import FastAPI, status
from httpx import AsyncClient
from issues_env import PROJECT_YAML, write_issues_config
from linked_github import LinkedGitHub
from mirror_github import REPO, FakeApp
from mirror_rows import ask_comparison, changed_since
from pass_env import id_of, sync_pass
from task_repo import write

READY, PLANNED, NEEDS_HUMAN = "fact:ready", "fact:planned", "fact:needs-human"
LIB, SECRET = "acme/lib", "acme/secret"  # another project's task repository, and one no project syncs
TASK = "gh:acme/app#1"


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> LinkedGitHub:
    github = LinkedGitHub()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(github))
    return github


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    config, home = write_issues_config(tmp_path), tmp_path / "lib"
    write(home, {".fact/project.yaml": PROJECT_YAML.replace("name: issues", "name: lib").replace("acme/app", LIB)})
    with config.open("a", encoding="utf-8") as file:
        file.write(f"  - name: lib\n    home: {LIB}\n    path: {home.as_posix()}\n")
    monkeypatch.setenv(CONFIG_VAR, str(config))
    reset_settings()
    yield Settings()
    reset_settings()


async def _sync(app: FastAPI, github: LinkedGitHub, seconds: float = 60) -> SyncReport:
    return await sync_pass(app.state.settings, app.state.sessions, FakeApp(github), Deadline(seconds))


async def _sync_all(app: FastAPI, github: LinkedGitHub) -> SyncReport:
    """Run each project's pass twice: the first reads the links of `issues` before `lib`'s repository is in reach."""
    first = await _sync(app, github)
    assert first.held == []
    return await _sync(app, github)


async def _seen(app: FastAPI) -> tuple[ReadyTask, TaskCheck]:
    """Return the task as the scheduler sees it in the mirror, and as a start reads it from GitHub."""
    settings: Settings = app.state.settings
    async with app.state.sessions() as session:
        ready = await ready_tasks(settings, session)
        found = await find_task(settings, session, list(settings.projects), TASK, "issues")
    return next(t for t in ready.tasks if t.task_key == TASK), found.check


async def test_a_blocker_in_another_projects_private_repository_holds_the_task_until_it_is_done(
    app: FastAPI, github: LinkedGitHub
) -> None:
    github.add(1, READY, blocked_by=[2])
    github.add(2, PLANNED)
    github.repos[2] = LIB

    await _sync_all(app, github)

    task, check = await _seen(app)
    assert (task.task_hold, task.waiting_on, check.missing_deps) == (Hold.DEPENDENCY, [f"gh:{LIB}#2"], [f"gh:{LIB}#2"])
    assert (task.waits_on_hidden, check.waits_on_hidden, github.comments) == (False, False, [])

    github.issues[2].state, github.issues[2].reason, github.issues[2].updated = "closed", "completed", 50
    await changed_since(app)
    await _sync(app, github)

    task, check = await _seen(app)
    assert (task.task_hold, check.missing_deps) == (None, [])


async def test_a_parent_in_another_projects_private_repository_gates_the_task(
    app: FastAPI, github: LinkedGitHub
) -> None:
    github.add(1, READY, parent=3)
    github.add(3, PLANNED, "type:chore")
    github.repos[3] = LIB

    await _sync(app, github)
    await ask_comparison(app)  # nothing says a parent is hidden: the comparison finds it, once `lib` was read too
    await _sync(app, github)

    task, check = await _seen(app)
    assert (task.task_hold, task.gated_by, check.gated_by) == (Hold.PARENT, f"gh:{LIB}#3", f"gh:{LIB}#3")

    github.issues[3].labels, github.issues[3].updated = [READY, "type:chore"], 50
    await changed_since(app)
    await _sync(app, github)

    task, check = await _seen(app)
    assert (task.task_hold, check.gated_by) == (None, None)


@pytest.mark.parametrize("hides", ["null", "count"])
async def test_a_task_with_a_hidden_blocker_is_held_once_and_free_once_the_link_is_gone(
    app: FastAPI, client: AsyncClient, github: LinkedGitHub, hides: Literal["null", "count"]
) -> None:
    github.hides = hides
    github.add(1, READY, blocked_by=[4])
    github.add(4)
    github.repos[4] = SECRET

    assert (await _sync_all(app, github)).held == [TASK]
    assert NEEDS_HUMAN in github.issues[1].labels
    assert [(n, SECRET in text) for n, text in github.comments] == [(1, False)]

    github.issues[1].labels.remove(NEEDS_HUMAN)  # a person released it, the link still there
    github.issues[1].updated = 200
    await changed_since(app)
    assert (await _sync(app, github)).held == []
    task, check = await _seen(app)
    assert (task.task_hold, check.waits_on_hidden) == (Hold.DEPENDENCY, True)
    refused = await client.post("/api/v1/runs", json={"task_key": TASK, "project": "issues"})
    assert refused.status_code == status.HTTP_409_CONFLICT, refused.text
    assert len(github.comments) == 1

    github.issues[1].blocked_by = []  # GitHub moves no `updated_at` for it: the pass reads the task again by itself
    await _sync(app, github)
    task, check = await _seen(app)
    assert (task.task_hold, check.waits_on_hidden) == (None, False)


@pytest.mark.parametrize("lib_has_cursor", [False, True])
async def test_a_link_hidden_before_its_repository_was_read_holds_nothing_until_it_is_read_again(
    app: FastAPI, github: LinkedGitHub, *, lib_has_cursor: bool
) -> None:
    github.add(1, READY, blocked_by=[2])
    github.add(2, PLANNED)
    github.repos[2] = LIB
    async with app.state.sessions() as session:  # acme/app is compared first, as its project's first sync does
        synced = SyncedRepos({REPO: (REPO, "issues")})
        project_id, limits = await id_of(session, "issues"), (Budgets(0), Deadline(60))
        ctx = SyncContext(session, FakeApp(github), "issues", project_id, synced, (REPO,), *limits)
        await compare_repo(ctx, REPO)
        if lib_has_cursor:  # its own first sync started since
            session.add(TaskCursor(repo=LIB, budgets={}))
            await session.commit()

    cut = await _sync(app, github, seconds=0)  # the time box ends before the pass reads anything
    task, _ = await _seen(app)
    assert (cut.held, github.comments, task.waits_on_hidden) == ([], [], True)

    assert (await _sync_all(app, github)).held == []
    task, _ = await _seen(app)
    assert (task.waits_on_hidden, task.waiting_on) == (False, [f"gh:{LIB}#2"])


def test_a_count_says_nothing_of_the_blockers_past_the_page_read() -> None:
    ref = {"number": 2, "state": "OPEN", "repository": {"nameWithOwner": LIB}}
    blockers = {"nodes": [ref] * 100, "pageInfo": {"hasNextPage": True}}
    node = {**ref, "blockedBy": blockers, "issueDependenciesSummary": {"totalBlockedBy": 101}}

    assert not from_graphql(node).hidden_blocker
    blockers["pageInfo"] = {"hasNextPage": False}
    assert from_graphql(node).hidden_blocker
