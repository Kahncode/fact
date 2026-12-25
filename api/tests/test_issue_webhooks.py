# ruff: noqa: F811 - fixtures imported from webhook_env by name
"""An issue's webhook: on the to-read list before the answer, read in batches after it, by whoever is there to."""

import asyncio
from typing import Any

import pytest
from fact.api.mirror import store
from fact.api.routers import github_webhook
from fact.api.sync import read_list
from fact.api.sync.read_and_start import read_left
from fact.api.sync.read_list import ListReader
from fastapi import FastAPI
from httpx import AsyncClient
from issues_env import PROJECT
from mirror_github import REPO, FakeApp, MirrorGitHub
from mirror_rows import load, to_read
from webhook_env import SignalTemporal, deliver, github, github_client, issue, settings, temporal  # noqa: F401 - fixtures

READY = "fact:ready"


async def test_labelling_an_issue_ready_mirrors_it_and_starts_it_without_a_sync_pass(
    app: FastAPI, github_client: AsyncClient, github: MirrorGitHub, temporal: SignalTemporal
) -> None:
    github.add(1, READY, "type:bug")

    await deliver(github_client, "issues", "d-1", {"action": "labeled", "issue": issue(1), "label": {"name": READY}})

    async with app.state.sessions() as session:
        row = await store.find(session, "gh:acme/app#1")
    assert row is not None
    assert (row.project, READY in row.labels) == (PROJECT, True)
    assert temporal.started == ["run-gh-acme-app-1-1"]


async def test_a_sub_issues_delivery_updates_both_issues_relations(
    app: FastAPI, github_client: AsyncClient, github: MirrorGitHub, temporal: SignalTemporal
) -> None:
    github.add(5, "fact:planned")
    github.add(6, READY)
    await deliver(github_client, "issues", "d-1", {"action": "opened", "issue": issue(5)})
    github.issues[6].parent = 5

    payload = {"action": "sub_issue_added", "parent_issue": issue(5), "sub_issue": issue(6)}
    await deliver(github_client, "sub_issues", "d-2", payload)

    async with app.state.sessions() as session:
        rows = await load(session)
    parent, child = rows["gh:acme/app#5"], rows["gh:acme/app#6"]
    assert (parent.sub_issues, child.parent) == (["gh:acme/app#6"], "gh:acme/app#5")
    assert temporal.started == []  # its parent is not ready


async def test_a_burst_of_deliveries_about_a_few_issues_is_read_in_a_few_batches(
    app: FastAPI,
    github_client: AsyncClient,
    github: MirrorGitHub,
    temporal: SignalTemporal,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: 175 events about 17 issues took 266 reads, one after the other."""
    issues, events = range(1, 18), 51  # three each: enough to tell a read per event from a few batches
    for n in issues:
        github.add(n, "fact:planned")
    batches: list[int] = []
    all_in, received = asyncio.Event(), 0
    real_batch, real_handle = read_list.read_batch, github_webhook.handle

    async def slow_batch(client: AsyncClient, wanted: list[Any]) -> Any:  # noqa: ANN401
        batches.append(len(wanted))
        async with asyncio.timeout(30):
            await all_in.wait()  # GitHub answers only once every delivery is in
        return await real_batch(client, wanted)

    async def handled(*args: Any) -> None:  # noqa: ANN401
        nonlocal received
        received += 1
        if received == events:
            all_in.set()
        await real_handle(*args)

    monkeypatch.setattr(read_list, "read_batch", slow_batch)
    monkeypatch.setattr(github_webhook, "handle", handled)

    at_once = asyncio.Semaphore(10)

    async def send(n: int) -> None:
        async with at_once:
            edited = {"action": "edited", "issue": issue(1 + n % len(issues))}
            await deliver(github_client, "issues", f"d-{n}", edited)

    await asyncio.gather(*(send(n) for n in range(events)))

    assert len(batches) <= 3  # noqa: PLR2004 - what the first delivery listed, then the rest
    async with app.state.sessions() as session:
        assert len(await store.find_many(session, [f"gh:{REPO}#{n}" for n in issues])) == len(issues)
    assert temporal.started == []


async def test_an_issue_answered_for_and_not_read_before_a_restart_is_read_by_the_sync_service(
    app: FastAPI,
    github_client: AsyncClient,
    github: MirrorGitHub,
    temporal: SignalTemporal,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    github.add(1, READY, "type:bug")

    async def stopped(*_args: Any) -> None:  # noqa: ANN401 - the API ends right after its answer
        return

    monkeypatch.setattr(github_webhook, "handle", stopped)
    await deliver(github_client, "issues", "d-1", {"action": "labeled", "issue": issue(1)})
    assert (temporal.started, await to_read(app)) == ([], {f"gh:{REPO}#1"})

    await read_left(app.state, ListReader(app.state.settings, app.state.sessions, FakeApp(github)))  # type: ignore[arg-type]

    assert (temporal.started, await to_read(app)) == (["run-gh-acme-app-1-1"], set())


async def test_a_transferred_issue_leaves_under_its_old_key_and_is_read_under_its_new_one(
    app: FastAPI, github_client: AsyncClient, github: MirrorGitHub
) -> None:
    github.add(1, "fact:planned")
    await deliver(github_client, "issues", "d-1", {"action": "opened", "issue": issue(1)})
    github.issues[2] = github.issues.pop(1)

    moved = {"action": "transferred", "issue": issue(1), "changes": {"new_issue": issue(2)}}
    await deliver(github_client, "issues", "d-2", moved)

    async with app.state.sessions() as session:
        assert set(await load(session)) == {f"gh:{REPO}#2"}


async def test_a_renamed_label_reads_the_mirrored_issues_that_carried_it(
    app: FastAPI, github_client: AsyncClient, github: MirrorGitHub
) -> None:
    for n, label in [(1, "area:ui"), (2, "area:api")]:
        github.add(n, "fact:planned", label)
        await deliver(github_client, "issues", f"d-{n}", {"action": "opened", "issue": issue(n)})
    github.issues[1].labels = ["fact:planned", "area:web"]
    github.requests.clear()

    renamed = {"action": "edited", "label": {"name": "area:web"}, "changes": {"name": {"from": "area:ui"}}}
    await deliver(github_client, "label", "d-3", renamed)

    async with app.state.sessions() as session:
        rows = await load(session)
    assert rows[f"gh:{REPO}#1"].labels == ["fact:planned", "area:web"]
    assert github.paths("POST", "/graphql") == [200]
