"""Editing fact's labels on a task from its page, against the fake GitHub: what is written, and the mirror after."""

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from fact.core.github import app as github_app
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from issues_env import PROJECT, write_issues_config
from mirror_github import FakeApp, MirrorGitHub
from mirror_rows import load, to_read

TASKS = f"/api/v1/projects/{PROJECT}/tasks"


@pytest.fixture
def github() -> MirrorGitHub:
    github = MirrorGitHub()
    github.add(1, "fact:ready", "priority:low", "type:bug", "type:epic", "complexity:trivial", "area:ui")
    github.add(2, "fact:ready", state="closed", reason="completed")
    return github


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, github: MirrorGitHub) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(github))
    reset_settings()
    yield Settings()
    reset_settings()


async def test_each_field_given_replaces_its_labels_and_the_rest_stay(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub
) -> None:
    change = {"ready": False, "priority": "high", "type": "feature", "complexity": "standard"}

    response = await client.patch(f"{TASKS}/gh:acme/app%231/labels", json=change)

    assert response.status_code == 200  # noqa: PLR2004
    expected = {"fact:planned", "priority:high", "type:feature", "type:epic", "complexity:standard", "area:ui"}
    assert set(github.issues[1].labels) == expected
    assert response.json()["priority"] == "high"
    assert response.json()["state"] == "planned"
    async with app.state.sessions() as session:
        assert set((await load(session))["gh:acme/app#1"].labels) == expected
    # a field left out keeps its label
    await client.patch(f"{TASKS}/gh:acme/app%231/labels", json={"ready": True})
    assert set(github.issues[1].labels) == expected - {"fact:planned"} | {"fact:ready"}
    # an idea is one no more, whichever way the switch goes
    for ready, label in ((True, "fact:ready"), (False, "fact:planned")):
        github.add(3, "Fact:Idea", "fact:ready", "area:ui")
        await client.patch(f"{TASKS}/gh:acme/app%233/labels", json={"ready": ready})
        assert set(github.issues[3].labels) == {label, "area:ui"}
    closed = await client.patch(f"{TASKS}/gh:acme/app%232/labels", json={"priority": "low"})
    assert closed.status_code == 409  # noqa: PLR2004


async def test_the_page_shows_what_was_saved_though_the_read_after_it_failed(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = f"{TASKS}/gh:acme/app%231"
    assert (await client.get(page)).json()["priority"] == "low"  # mirrored
    monkeypatch.setattr(github, "_graphql", lambda _request: httpx.Response(502, json={"message": "Bad Gateway"}))

    saved = await client.patch(f"{page}/labels", json={"ready": False, "priority": "high"})

    shown = (await client.get(page)).json()
    assert (saved.json()["priority"], shown["priority"]) == ("high", "high")
    assert set(shown["labels"]) == set(github.issues[1].labels)
    assert shown["state"] == "planned"
    assert await to_read(app) == {"gh:acme/app#1"}  # the rest is read again
