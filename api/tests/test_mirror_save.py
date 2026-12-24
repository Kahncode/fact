"""Saving issues read from GitHub writes only what differs, with what it moves on other tasks, in one transaction."""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from fact.api.mirror import save
from fact.api.mirror.issue import TRUSTED, Issue, Ref, Trust
from fact.api.mirror.links import named_by_tasks, namers
from fact.api.mirror.repos import SyncedRepos
from fact.api.mirror.save import save_issues
from fact.core.models import Project, Run
from fact.core.task_mirror_models import MirroredTask, TaskLink, TaskLinkType
from fastapi import FastAPI
from mirror_rows import load
from sqlalchemy import delete, event, select, text
from sqlalchemy.ext.asyncio import AsyncSession

REPO = "acme/app"
SYNCED = SyncedRepos({REPO: (REPO, "fact")})
UPDATED = datetime(2026, 12, 1, tzinfo=UTC)
NOW = datetime(2026, 12, 2, tzinfo=UTC)
LATER = datetime(2026, 12, 3, tzinfo=UTC)


def key(n: int) -> str:
    return f"gh:{REPO}#{n}"


def ref(n: int, state: str = "open") -> Ref:
    return Ref(key(n), f"I_{n}", state, "completed" if state == "closed" else None)


def issue(n: int, **fields: Any) -> Issue:  # noqa: ANN401
    read = {"labels": ["fact:ready"], "updated_at": UPDATED, "depends_on": [], "sub_issues": [], "blockers": []}
    read |= {"state": "open", "close_reason": None, "relations": True, "trust": Trust(decided=True), "body": f"Do {n}."}
    return Issue(key=key(n), repo=REPO, node_id=f"I_{n}", title=f"Issue {n}", **(read | fields))


def closed(n: int, **fields: Any) -> Issue:  # noqa: ANN401
    return issue(n, state="closed", close_reason="completed", updated_at=LATER, closed_at=LATER, **fields)


async def _save(app: FastAPI, *issues: Issue, now: datetime = NOW) -> None:
    async with app.state.sessions() as session:
        await save_issues(session, issues, SYNCED, now)
        await session.commit()


async def _waiting(app: FastAPI) -> dict[int, list[str]]:
    async with app.state.sessions() as session:
        return {int(k.split("#")[1]): list(row.waiting_on) for k, row in (await load(session)).items()}


@contextmanager
def _statements(app: FastAPI) -> Iterator[list[tuple[str, int]]]:
    """Collect each statement run while it is open, with the rows it wrote."""
    engine, found = app.state.sessions.kw["bind"].sync_engine, []

    def record(_conn: object, cursor: Any, statement: str, *_: object) -> None:  # noqa: ANN401
        found.append((statement, cursor.rowcount))

    event.listen(engine, "after_cursor_execute", record)
    try:
        yield found
    finally:
        event.remove(engine, "after_cursor_execute", record)


async def test_reading_unchanged_issues_again_writes_one_statement_whatever_their_number(app: FastAPI) -> None:
    issues = [issue(n, blockers=[ref(1000 + n)], parent=ref(2000), depends_on=[key(3000)]) for n in range(1, 101)]
    await _save(app, *issues)

    with _statements(app) as few:
        await _save(app, *issues[:2], now=LATER)
    with _statements(app) as many:
        await _save(app, *issues, now=LATER)

    assert len(many) == len(few), many
    written = [(s, rows) for s, rows in many if rows > 0 and s.startswith(("UPDATE", "INSERT", "DELETE"))]
    assert [rows for _, rows in written] == [len(issues)]
    assert written[0][0].startswith("UPDATE tasks SET synced_at")
    assert not any("tasks.body" in s and "tasks.body IS NULL" not in s for s, _ in many)
    async with app.state.sessions() as session:
        read_at = (await load(session))[key(1)].relations_synced_at
    assert read_at is not None
    assert read_at.replace(tzinfo=UTC) == LATER


async def _blocked_family(app: FastAPI) -> None:
    """#2 is blocked by #1, and its sub-issue #3 inherits that."""
    await _save(app, issue(1), issue(2, blockers=[ref(1)], sub_issues=[ref(3)]), issue(3, parent=ref(2)))
    assert await _waiting(app) == {1: [], 2: [key(1), key(3)], 3: [key(1)]}


async def test_closing_a_blocker_frees_its_dependents_and_their_sub_issues_in_the_same_transaction(
    app: FastAPI,
) -> None:
    await _blocked_family(app)

    async with app.state.sessions() as session:
        await save_issues(session, [closed(1)], SYNCED, LATER)
        await session.commit()

    assert await _waiting(app) == {1: [], 2: [key(3)], 3: []}


async def test_a_failure_while_saving_leaves_neither_the_change_nor_its_effects(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _blocked_family(app)
    real = save.settle

    async def failing(*args: Any) -> None:  # noqa: ANN401
        await real(*args)
        raise RuntimeError

    monkeypatch.setattr(save, "settle", failing)

    with pytest.raises(RuntimeError):
        await _save(app, closed(1))

    async with app.state.sessions() as session:
        assert (await load(session))[key(1)].state == "open"
    assert await _waiting(app) == {1: [], 2: [key(1), key(3)], 3: [key(1)]}


async def test_a_minimal_row_goes_with_its_last_reference_and_stays_while_a_run_uses_it(app: FastAPI) -> None:
    await _save(app, issue(1, depends_on=[key(7), key(8), key(9)]), issue(2, blockers=[ref(9)]))
    async with app.state.sessions() as session:
        used = (await load(session))[key(8)]
        project = await session.scalar(select(Project.id).where(Project.name == "fact"))
        run = {"project_id": project, "task_key": used.key, "task_id": used.id, "workflow_type": "std"}
        session.add(Run(workflow_id="wf-8", **run))
        await session.commit()

    await _save(app, issue(1, updated_at=LATER))

    assert set(await _waiting(app)) == {1, 2, 8, 9}  # #9 is still named by #2


async def test_a_gone_issue_another_of_its_batch_still_names_is_kept_as_a_minimal_row(app: FastAPI) -> None:
    await _save(app, issue(5), issue(7, depends_on=[key(5)]))

    async with app.state.sessions() as session:
        await save_issues(session, [issue(7, depends_on=[key(5)])], SYNCED, LATER, gone={key(5): "deleted"})
        await session.commit()

    async with app.state.sessions() as session:
        rows = await load(session)
    assert {k: row.minimal for k, row in rows.items()} == {key(5): True, key(7): False}
    assert rows[key(7)].waiting_on == [key(5)]


async def test_links_missing_from_the_table_are_written_at_the_next_read(app: FastAPI) -> None:
    issues = [issue(1), issue(2, blockers=[ref(1)], sub_issues=[ref(3)]), issue(3, parent=ref(2))]
    await _save(app, *issues)
    async with app.state.sessions() as session:  # rows as an earlier version left them
        await session.execute(delete(TaskLink))
        await session.commit()

    await _save(app, *issues)  # nothing changed at GitHub

    assert await _waiting(app) == {1: [], 2: [key(1), key(3)], 3: [key(1)]}


async def test_a_body_edited_in_the_second_it_was_read_is_kept_at_the_next_read(app: FastAPI) -> None:
    await _save(app, issue(1), now=UPDATED)

    await _save(app, replace(issue(1), body="Do it better."), now=LATER)  # `updated_at` counts whole seconds

    async with app.state.sessions() as session:
        assert await session.scalar(select(MirroredTask.body)) == "Do it better."


async def test_who_names_a_task_is_looked_up_by_an_index(app: FastAPI) -> None:
    lookups: list[tuple[str, Any]] = []

    def record(_conn: object, _cursor: object, statement: str, parameters: Any, *_: object) -> None:  # noqa: ANN401
        if "task_links" in statement:
            lookups.append((statement, parameters))

    async with app.state.sessions() as session:
        connection = await session.connection()
        event.listen(connection.sync_connection, "before_cursor_execute", record)
        await namers(session, [key(1)], [TaskLinkType.PARENT, TaskLinkType.BLOCKER])
        await named_by_tasks(session, [key(1)])
        event.remove(connection.sync_connection, "before_cursor_execute", record)
        explain = "EXPLAIN QUERY PLAN "
        if connection.dialect.name == "postgresql":
            await session.execute(text("SET LOCAL enable_seqscan = off"))  # else it scans a table this small
            explain = "EXPLAIN "
        plans = [(await connection.exec_driver_sql(explain + sql, values)).all() for sql, values in lookups]

    assert len(plans) == 2  # noqa: PLR2004 - the two above
    assert all("ix_task_links_named_key_lower" in str(plan) for plan in plans), plans


async def _until_waiting(other: AsyncSession, pid: int) -> None:
    blocked = text("SELECT cardinality(pg_blocking_pids(:pid))")
    async with asyncio.timeout(5):
        while not await other.scalar(blocked, {"pid": pid}):  # noqa: ASYNC110 - the server's state, not an event
            await asyncio.sleep(0.01)


@pytest.mark.usefixtures("postgres_only")
async def test_on_postgres_a_blocker_closed_while_a_task_links_to_it_never_leaves_the_task_waiting(
    app: FastAPI,
) -> None:
    await _save(app, issue(1), issue(2))
    async with app.state.sessions() as linking, app.state.sessions() as closing:
        await save_issues(linking, [issue(2, blockers=[ref(1)])], SYNCED, LATER)  # reads #1 open, not committed yet
        pid = await closing.scalar(text("SELECT pg_backend_pid()"))
        closes = asyncio.ensure_future(save_issues(closing, [closed(1)], SYNCED, LATER))
        await _until_waiting(linking, pid)  # it cannot see the new link: it waits for it
        await linking.commit()
        async with asyncio.timeout(5):
            await closes
        await closing.commit()

    assert (await _waiting(app))[2] == []
    async with app.state.sessions() as session:
        assert (await load(session))[key(2)].trust == TRUSTED
