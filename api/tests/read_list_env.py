"""Two ready issues at the fake GitHub, and what the tests of the to-read list do with it: add, read, sync, look."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fact.api.mirror import to_read as listing
from fact.api.sync.budget import Deadline
from fact.api.sync.read_list import ListRead, ListReader, read_repo
from fact.api.sync.run import SyncReport
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from issues_env import write_issues_config
from mirror_github import REPO, FakeApp, MirrorGitHub
from mirror_rows import load
from pass_env import sync_pass

READY = "fact:ready"


def key(n: int) -> str:
    return f"gh:{REPO}#{n}"


@pytest.fixture
def github() -> MirrorGitHub:
    github = MirrorGitHub()
    github.add(1, READY)  # no relation: writing #1 locks no other row
    github.add(2, READY)
    return github


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    reset_settings()
    yield Settings()
    reset_settings()


async def add(app: FastAPI, *numbers: int) -> None:
    async with app.state.sessions() as session:
        await listing.add(session, [key(n) for n in numbers])
        await session.commit()


async def read(app: FastAPI, github: MirrorGitHub) -> ListRead:
    return await read_repo(ListReader(app.state.settings, app.state.sessions, FakeApp(github)), REPO)  # type: ignore[arg-type]


async def sync(app: FastAPI, github: MirrorGitHub) -> SyncReport:
    return await sync_pass(app.state.settings, app.state.sessions, FakeApp(github), Deadline(60))  # type: ignore[arg-type]


async def rows(app: FastAPI) -> dict[str, MirroredTask]:
    async with app.state.sessions() as session:
        return await load(session)
