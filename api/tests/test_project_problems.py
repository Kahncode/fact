"""
A project's problems (`fact.api.project_problems`): the banner's list, most severe first, and each one as it is stored.

Project `fact` runs on its `docker` pool (`fact/docker`, its `.fact/project.yaml`).
"""

from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api import pool_pauses, pools, project_home
from fact.api.project_home import HomeAccessError
from fact.api.project_problem_inbox import keep_all
from fact.core import generations
from fact.core.generations import Generation
from fact.core.models import Run
from fact.core.settings import REPO_ROOT
from fastapi import FastAPI
from httpx import AsyncClient
from problems_env import POOL, PROBLEMS, heartbeat, keep, problems, stored
from scheduler_env import add_run
from sqlalchemy import select, update

REFUSAL = {"class": "project", "home_sha": "a" * 40, "file": ".fact/project.yaml", "line": 3}


async def _refuse(client: AsyncClient) -> None:
    body = {
        "notification_type": "error",
        "project": "fact",
        "title": "Project fact: the worker refused its version",
        "body": "fact-check failed: .fact/project.yaml line 3",
        "dedupe_key": f"version_refused:fact:{'a' * 40}:",
        "refusal": REFUSAL,
    }
    assert (await client.post("/api/v1/notifications", json=body)).status_code == HTTPStatus.CREATED


def _checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, project_yaml: str) -> Path:
    """Read project `fact`'s `.fact/project.yaml` from a checkout of its own, written with `project_yaml`."""
    (tmp_path / ".fact").mkdir()
    (file := tmp_path / ".fact" / "project.yaml").write_text(project_yaml, encoding="utf-8")
    monkeypatch.setattr(project_home, "project_path", lambda _ref: tmp_path)
    return file


INVALID = "task_source:\n  kind: github\n"  # a 0.9-era config: `type` required, `kind` not permitted


async def test_a_refusal_is_an_error_while_no_version_runs_and_a_warning_once_one_does(
    app: FastAPI, client: AsyncClient
) -> None:
    await heartbeat(client, "m1")
    await _refuse(client)
    assert await problems(client) == [("config_refused", "warning")]  # the version before it runs
    await keep(app)
    assert await stored(app) == [("error", "warning")]  # whatever its worker sent it with

    directory = generations.generations_dir(app.state.settings.data_dir)
    generations.write(directory, Generation("1-aaaaaaaaaaaa", "a" * 40, incompatible={"fact": "refused"}))

    (problem,) = (await client.get(PROBLEMS)).json()
    assert (problem["case"], problem["severity"]) == ("config_refused", "error")
    assert (problem["detail"], problem["refusal"]["file"]) == (
        "fact-check failed: .fact/project.yaml line 3",
        REFUSAL["file"],
    )
    await keep(app)
    assert await stored(app) == [("error", "error")]
    assert problem["error"] == "fact-check failed: .fact/project.yaml line 3"  # the line's, with its file linked
    assert problem["file"] == {
        "text": ".fact/project.yaml, line 3",
        "url": f"https://github.com/Kahncode/fact/blob/{'a' * 40}/.fact/project.yaml#L3",
    }


@pytest.mark.parametrize(
    ("reason", "where", "line"),
    [
        (
            "runner `studio-mac`: harness codex needs CODEX_API_KEY",
            (None, None, None),
            ("Runner not set up: `studio-mac`, pool `docker`", "harness codex needs CODEX_API_KEY", None),
        ),
        (
            ".fact/workflows/standard.py, line 41: TypeError: boom",
            (".fact/workflows/standard.py", 41, "b" * 40),
            (
                "Workflow code error stops pool `docker`",
                "TypeError: boom",
                f"https://github.com/Kahncode/fact/blob/{'b' * 40}/.fact/workflows/standard.py#L41",
            ),
        ),
        (  # a base's or fact's own file: not in the home, so no link
            ".fact/workflows/standard.py, line 41: TypeError: boom",
            (".fact/workflows/standard.py", 41, None),
            ("Workflow code error stops pool `docker`", "TypeError: boom", None),
        ),
    ],
)
async def test_a_pool_stopped_by_fact_says_what_is_wrong_and_the_whole_error_apart(
    app: FastAPI,
    client: AsyncClient,
    reason: str,
    where: tuple[str | None, int | None, str | None],
    line: tuple[str | None, ...],
) -> None:
    await heartbeat(client, "m1")
    await add_run(client, 1, "fact:fact/a", project="fact", status="running")
    async with app.state.sessions() as session:
        run = (await session.scalars(select(Run))).one()
        await pool_pauses.pause_misconfigured(session, POOL, reason, run, {}, where=where)

    (problem,) = (await client.get(PROBLEMS)).json()

    assert (problem["headline"], problem["error"], (problem["file"] or {}).get("url")) == line


async def test_no_runner_connected_is_an_error_stored_until_one_connects(app: FastAPI, client: AsyncClient) -> None:
    assert await problems(client) == [("no_runner", "error")]
    await keep(app)
    assert await stored(app) == [("no_runner", "error")]

    await heartbeat(client, "m1")

    assert (await problems(client), await stored(app)) == ([], [])


async def test_a_project_falling_quiet_has_no_runners_problem_left_after_the_next_pass(
    app: FastAPI, client: AsyncClient
) -> None:
    await add_run(client, 1, "fact:fact/a", project="fact", status="running")
    assert (await client.post("/api/v1/projects/fact/pause")).status_code == HTTPStatus.OK
    assert ("no_runner", "error") in await stored(app)
    async with app.state.sessions() as session, session.begin():
        await session.execute(update(Run).values(status="finished"))

    async with app.state.sessions() as session:
        await keep_all(app.state.settings, session, skip={"fact"})  # the pass skips a quiet project

    assert await stored(app) == [("project_paused", "info")]


async def test_several_problems_list_the_most_severe_first_and_each_is_stored(
    app: FastAPI, client: AsyncClient
) -> None:
    await add_run(client, 1, "fact:fact/a", project="fact", status="running")  # else the project is quiet
    assert (await client.post("/api/v1/projects/fact/pause")).status_code == HTTPStatus.OK
    async with app.state.sessions() as session:
        await pool_pauses.set_pause(session, POOL, None, "Holding nightly runs", "person sam", only_later=False)
    await keep(app)

    found = (await client.get(PROBLEMS)).json()

    assert [(p["case"], p["severity"]) for p in found] == [
        ("no_runner", "error"),
        ("project_paused", "info"),
        ("pool_paused", "info"),
    ]
    assert found[2]["title"] == 'Runner pool `docker` paused by sam: "Holding nightly runs"'
    assert await stored(app) == [("no_runner", "error"), ("pool_paused", "info"), ("project_paused", "info")]


@pytest.mark.parametrize("hold", [None, "its project is not served"])
async def test_a_quiet_projects_absent_or_idle_runners_are_no_problem(
    app: FastAPI, client: AsyncClient, hold: str | None
) -> None:
    if hold:
        await heartbeat(client, "m1", hold)
    assert (await client.post("/api/v1/projects/fact/pause")).status_code == HTTPStatus.OK

    assert await problems(client) == [("project_paused", "info")]
    assert await stored(app) == [("project_paused", "info")]


async def test_the_paused_banner_is_case_8_and_resuming_resolves_what_is_stored(
    app: FastAPI, client: AsyncClient
) -> None:
    await heartbeat(client, "m1")
    await add_run(client, 1, "fact:fact/a", project="fact", status="running")
    await add_run(client, 2, "fact:fact/plan-1", "plan", project="fact", status="waiting")
    await add_run(client, 3, "fact:fact/b", project="fact", status="finished", outcome="succeeded")
    assert (await client.post("/api/v1/projects/fact/pause")).status_code == HTTPStatus.OK

    (problem,) = (await client.get(PROBLEMS)).json()
    assert (problem["case"], problem["severity"]) == ("project_paused", "info")
    assert problem["title"] == "fact is paused: fact starts nothing by itself."
    assert (problem["open_runs"], problem["open_chats"]) == (1, 1)
    assert await stored(app) == [("project_paused", "info")]

    assert (await client.post("/api/v1/projects/fact/resume")).status_code == HTTPStatus.OK

    assert (await problems(client), await stored(app)) == ([], [])


async def test_a_config_the_api_cannot_validate_is_config_refused_until_it_reads_again(
    app: FastAPI, client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = _checkout(tmp_path, monkeypatch, INVALID)

    (problem,) = (await client.get(PROBLEMS)).json()  # its pools unknown: no `no_runner`
    assert (problem["case"], problem["severity"]) == ("config_refused", "error")
    assert "task_source" in problem["detail"]
    assert problem["refusal"]["file"] == ".fact/project.yaml"
    await keep(app)
    assert await stored(app) == [("error", "error")]

    file.write_text((REPO_ROOT / ".fact" / "project.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    await keep(app)

    assert await problems(client) == [("no_runner", "error")]
    assert await stored(app) == [("no_runner", "error")]


async def test_a_home_unreachable_is_no_config_refused_and_keeps_one_already_raised(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def unreachable(*_args: object) -> None:
        msg = "cannot read .fact/project.yaml of Kahncode/fact: GitHub is down"
        raise HomeAccessError(msg)

    with monkeypatch.context() as patch:
        patch.setattr(pools, "project_settings", unreachable)
        assert await problems(client) == []  # never read: no pool, no problem

    _checkout(tmp_path, monkeypatch, INVALID)
    assert await problems(client) == [("config_refused", "error")]
    monkeypatch.setattr(pools, "project_settings", unreachable)

    assert await problems(client) == [("config_refused", "error")]  # an outage does not clear it


async def test_a_worker_refusal_and_the_apis_own_read_are_one_config_refused(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _checkout(tmp_path, monkeypatch, INVALID)
    await _refuse(client)

    (problem,) = (await client.get(PROBLEMS)).json()

    assert (problem["case"], problem["severity"]) == ("config_refused", "error")
    assert problem["dedupe_key"].startswith("version_refused:fact:")
