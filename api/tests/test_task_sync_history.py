"""A pass's cost follows what is due and what changed, never the closed tasks the mirror keeps."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fact.api.sync.budget import Deadline
from fact.api.sync.run import sync_pass
from fact.core.models import Project, Run
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from issues_env import PROJECT, write_issues_config
from mirror_github import REPO, FakeApp, MirrorGitHub
from mirror_rows import ask_comparison
from sqlalchemy import event, select

READY = "fact:ready"
CLOSED = 50


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    reset_settings()
    yield Settings()
    reset_settings()


@contextmanager
def _reads(app: FastAPI) -> Iterator[list[tuple[str, int]]]:
    """Collect each statement run while it is open, with the number of rows the database sent back."""
    engine, found = app.state.sessions.kw["bind"].sync_engine, []

    def record(_conn: object, cursor: Any, statement: str, *_: object) -> None:  # noqa: ANN401
        found.append((statement, len(cursor._rows)))  # noqa: SLF001 - both async drivers fetch every row at once

    event.listen(engine, "after_cursor_execute", record)
    try:
        yield found
    finally:
        event.remove(engine, "after_cursor_execute", record)


async def _pass(app: FastAPI, github: MirrorGitHub) -> list[tuple[str, int]]:
    """One pass with its comparison due."""
    await ask_comparison(app)
    with _reads(app) as found:
        await sync_pass(app.state.settings, app.state.sessions, FakeApp(github), Deadline(60))  # type: ignore[arg-type]
    return found


def _closed(n: int, now: datetime) -> MirroredTask:
    row = MirroredTask(key=f"gh:{REPO}#{n}", project=PROJECT, repo=REPO, labels=[READY], state="closed")
    row.close_reason, row.waiting_on, row.synced_at, row.relations_synced_at = "completed", [], now, now
    row.parent, row.blockers = f"gh:{REPO}#1", [f"gh:{REPO}#{n + 1}"]
    return row


async def test_closed_tasks_change_neither_the_rows_nor_the_queries_of_a_pass(app: FastAPI) -> None:
    github = MirrorGitHub()
    github._limits = lambda _resource: {}  # type: ignore[method-assign]  # noqa: SLF001 - its reset moves with the clock
    github.add(1, READY, "type:feature", body="Depends on #2\n")
    github.add(2, READY, "type:feature")
    for _ in range(2):  # the second lists the changes once, for their ETag
        await _pass(app, github)
    before = await _pass(app, github)

    async with app.state.sessions() as session:
        rows = [_closed(n, datetime.now(UTC)) for n in range(100, 100 + CLOSED)]
        session.add_all(rows)
        await session.flush()
        project = await session.scalar(select(Project.id).where(Project.name == PROJECT))
        ended = {"workflow_type": "std", "status": "finished", "outcome": "succeeded", "project_id": project}
        ended["holds_slot"] = False
        session.add_all(Run(workflow_id=f"wf-{r.id}", task_key=r.key, task_id=r.id, **ended) for r in rows)
        await session.commit()

    assert await _pass(app, github) == before
