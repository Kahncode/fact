"""A chat's choices (`fact.api.chat_choices`): served for the picker, each off with why, a bad pick refused at start."""

from collections.abc import AsyncIterator, Iterator
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api import capacity
from fact.api.version_needs import ReportedNeeds, record_needs
from fact.core.chat_choices import StepChoices, choice_spec
from fact.core.harness_needs import HarnessOption, WorkflowNeeds
from fact.core.model_columns import utcnow
from fact.core.models import Project
from fact.core.settings import Settings, reset_settings
from fact.sdk import claude_code, codex
from fastapi import FastAPI
from httpx import AsyncClient, Response
from planning_env import FakeTemporal, add_output, new_task, planner_settings, planning_app
from run_start_env import finish
from scheduler_env import connect_runner
from sqlalchemy import select
from task_repo import PROJECT

CHOICES = StepChoices(
    workflow="chat",
    step="chat",
    choices=(
        choice_spec("Opus", claude_code(model="opus")),
        choice_spec("Sonnet", claude_code(model="sonnet")),
        choice_spec("GPT", codex()),
    ),
)


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    found = planner_settings(tmp_path, acme_home, monkeypatch)
    config = acme_home / ".fact" / "project.yaml"
    pools = "pools: [{name: claude-code}, {name: codex, priority: 10}]"
    own = "pools:\n  - name: local\n    max_concurrent_runs: 1"
    config.write_text(config.read_text(encoding="utf-8").replace(own, pools), encoding="utf-8")
    yield found
    reset_settings()


@pytest.fixture
def temporal() -> FakeTemporal:
    return FakeTemporal()


@pytest.fixture
async def app(settings: Settings, temporal: FakeTemporal) -> AsyncIterator[FastAPI]:
    async with planning_app(settings, temporal) as application:
        yield application


CLAUDE, CODEX = HarnessOption(name="claude-code", label="Claude Code"), HarnessOption(name="codex", label="Codex")
NEEDS = WorkflowNeeds(workflow="chat", choices={"Opus": CLAUDE, "Sonnet": CLAUDE, "GPT": CODEX})


async def _report(app: FastAPI, *machines: str) -> None:
    """Record the choices and their needs, as a runner reports them; each pool's machine has the one harness named."""
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert project is not None
        project.chat_choices = [CHOICES.model_dump(mode="json")]
        await record_needs(session, project, ReportedNeeds(version="v-1", needs=[NEEDS]))
        await session.commit()
    for harness in machines:
        await connect_runner(app.state, f"{PROJECT}/{harness}", machine=harness, signs_in={harness: "subscription"})


def _offs(body: dict) -> dict[str, str | None]:
    return {c["name"]: c["off"] for c in body["choices"]}


async def _choices(client: AsyncClient) -> dict:
    return (await client.get(f"/api/v1/projects/{PROJECT}/chat-choices")).json()


async def _start(client: AsyncClient, choice: str | None = None) -> Response:
    return await client.post(
        f"/api/v1/projects/{PROJECT}/planning-sessions", json={"message": "An idea", "choice": choice}
    )


async def test_every_choice_some_pool_can_run_is_open_and_its_chat_runs_on_that_pool(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    assert (await _choices(client))["step"] is None  # a step without choices: no picker
    await _report(app, "claude-code", "codex")

    offered = await _choices(client)
    pools = {}
    for choice in ("Sonnet", "GPT"):
        started = await _start(client, choice)
        assert started.status_code == HTTPStatus.CREATED, started.text
        spec = temporal.started[-1][1]
        pools[spec.choice] = spec.runner_pool

    assert (offered["pick"], offered["started"], offered["blocked"]) == ("Opus", False, None)
    assert _offs(offered) == {"Opus": None, "Sonnet": None, "GPT": None}
    assert pools == {"Sonnet": f"{PROJECT}/claude-code", "GPT": f"{PROJECT}/codex"}


@pytest.mark.parametrize(("choice", "free"), [("Opus", (10, 10)), ("GPT", (10, 9))])
async def test_a_prepared_chat_takes_a_slot_only_where_its_pick_needs_another_pool(
    app: FastAPI, client: AsyncClient, choice: str, free: tuple[int, int]
) -> None:
    await _report(app, "claude-code", "codex")
    prepared = await client.post(f"/api/v1/projects/{PROJECT}/chat/prepare")  # on Opus's pool, the first choice's
    assert prepared.json() == {"prepared": True}

    started = await _start(client, choice)

    assert started.status_code == HTTPStatus.CREATED, started.text
    async with app.state.sessions() as session:
        runners = await capacity.connected(session, utcnow())
    assert tuple(runners[f"{PROJECT}/{pool}"][0].free for pool in ("claude-code", "codex")) == free


async def test_a_new_chat_starts_on_the_first_choice_a_pool_can_run_and_one_none_can_is_refused(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await _report(app)
    await connect_runner(app.state, f"{PROJECT}/codex", signs_in={"codex": "subscription"})
    await connect_runner(app.state, f"{PROJECT}/claude-code", machine="m2", signs_in={"claude-code": "missing"})

    offered = await _choices(client)
    refused = await _start(client, "Opus")
    started = await _start(client)

    missing = "No runner pool has Claude Code"
    assert (offered["pick"], _offs(offered)) == ("GPT", {"Opus": missing, "Sonnet": missing, "GPT": None})
    assert [c["name"] for c in offered["choices"] if c["default"]] == ["GPT"]
    assert (refused.status_code, refused.json()["detail"]) == (HTTPStatus.CONFLICT, missing)
    assert started.status_code == HTTPStatus.CREATED, started.text
    spec = temporal.started[-1][1]
    assert (spec.choice, spec.runner_pool) == ("GPT", f"{PROJECT}/codex")
    assert spec.choices_off == {"Opus": missing, "Sonnet": missing}


async def test_with_no_pool_for_any_choice_the_chat_says_what_is_missing_and_does_not_start(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await _report(app)
    for n, pool in enumerate(("claude-code", "codex")):
        await connect_runner(app.state, f"{PROJECT}/{pool}", machine=f"m{n}")

    offered, refused = await _choices(client), await _start(client)

    assert offered["blocked"] == "No runner pool has Claude Code or Codex"
    assert (refused.status_code, refused.json()["detail"]) == (HTTPStatus.CONFLICT, offered["blocked"])
    assert temporal.started == []


async def test_a_draft_keeps_its_pick_and_refuses_another_harness_s(app: FastAPI, client: AsyncClient) -> None:
    await _report(app, "claude-code", "codex")
    draft = await new_task(client)
    run_id = draft["run"]["run_id"]
    await add_output(
        app, run_id, "session", {"run_id": run_id, "stage_id": "chat", "session_id": "s-1", "choice": "Sonnet"}
    )
    await finish(client, run_id, "stopped")

    offered = (await client.get(f"/api/v1/runs/{run_id}/chat/choices")).json()
    key = draft["key"]
    refused = await client.post(
        f"/api/v1/projects/{PROJECT}/tasks/{key}/plan", json={"message": "Go on", "choice": "GPT"}
    )

    assert (offered["pick"], offered["started"]) == ("Sonnet", True)
    assert _offs(offered)["GPT"] == "New chat only: this one runs on Claude Code"
    assert (refused.status_code, refused.json()["detail"]) == (
        HTTPStatus.CONFLICT,
        "New chat only: this one runs on Claude Code",
    )
