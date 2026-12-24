"""A task body is read from the database only where it is used: the mirror's passes over many rows leave it there."""

from fact.api.mirror.derived import refresh
from fact.api.mirror.store import find
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from sqlalchemy import inspect

KEY = "fact:fact/nightly"


async def test_a_refresh_leaves_bodies_in_the_database_and_one_task_is_read_with_its_body(app: FastAPI) -> None:
    async with app.state.sessions() as session:
        session.add(MirroredTask(key=KEY, project="fact", state="open", body="The long description"))
        await session.commit()

    async with app.state.sessions() as session:
        rows = await refresh(session, [KEY])
        assert "body" in inspect(rows[KEY]).unloaded

        row = await find(session, KEY)
        assert row is not None
        assert row.body == "The long description"
