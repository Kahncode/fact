"""Read the to-read list and fill the pools of the projects it changed: the API's after a webhook, the service's."""

from collections.abc import Iterable

from fact.api.mirror import to_read
from fact.api.scheduler import start_ready
from fact.api.sync.read_list import ListReader, read_repo
from fact.core.model_columns import utcnow
from starlette.datastructures import State


async def read_and_start(state: State, reader: ListReader, repos: Iterable[str]) -> None:
    """Read what is due of each of `repos`, then `start_next` for each project where something it reads changed."""

    async def start(projects: set[str]) -> None:
        for project in sorted(projects):
            await start_ready(state, project)

    for repo in repos:
        await read_repo(reader, repo, start)


async def read_left(state: State, reader: ListReader) -> None:
    """Read whatever is due on the list, as after a restart or a failed read: one narrow read when nothing is."""
    async with state.sessions() as session:
        repos = await to_read.due_repos(session, utcnow())
    await read_and_start(state, reader, repos)
