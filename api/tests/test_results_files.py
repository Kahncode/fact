"""The runs a results chat's agent reads (`fact.api.routers.runner_results`): its subject's, and no other run's."""

from collections.abc import AsyncIterator, Iterator
from http import HTTPStatus
from pathlib import Path

import pytest
from experiments_env import experiment_settings, exposed_runs, project_id
from fact.api import results_files
from fact.core.artifacts import step_key
from fact.core.enums import RunStatus
from fact.core.models import Run, Step
from fact.core.settings import Settings, reset_settings
from fact.core.tasks import ResultsSubject, internal_key, results_chat_name
from fastapi import FastAPI
from httpx import AsyncClient
from planning_env import FakeTemporal, planning_app
from task_repo import PROJECT

URL = "/api/v1/runner/runs/r-chat/results"


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    yield experiment_settings(tmp_path, acme_home, monkeypatch)
    reset_settings()


@pytest.fixture
async def app(settings: Settings) -> AsyncIterator[FastAPI]:
    async with planning_app(settings, FakeTemporal()) as application:
        yield application


async def _chat_and_steps(app: FastAPI) -> None:
    """Write a chat on experiment `always`, and an agent step with a transcript for each run of the project."""
    runs = await exposed_runs(app)
    async with app.state.sessions() as session:
        key = internal_key(PROJECT, results_chat_name(ResultsSubject.EXPERIMENT, "always", 1))
        chat = Run(id="r-chat", workflow_id="wf-chat", project_id=await project_id(app), task_key=key, built_in=True)
        chat.workflow_type, chat.status, chat.holds_slot = "results", RunStatus.RUNNING, False
        session.add(chat)
        for run_id in runs:
            transcript = step_key(run_id, "implement", 1, "transcript.jsonl")
            app.state.artifacts.put_bytes(transcript, f"said in {run_id}".encode())
            step = Step(id=f"s-{run_id}", run_id=run_id, stage_id="implement", executor="agent")
            step.transcript_ref = transcript
            session.add(step)
        await session.commit()


async def test_a_chat_reads_its_subjects_newest_runs_and_their_transcripts_alone(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _chat_and_steps(app)
    monkeypatch.setattr(results_files, "MAX_RUNS", 2)

    listed = (await client.get(URL)).json()

    assert [(run["id"], run["arm"], len(run["steps"])) for run in listed["runs"]] == [
        ("r-default", "default", 1),
        ("r-on-2", "on", 1),
    ]
    assert listed["more"] is True  # r-on-1 is older: past the limit
    assert (await client.get(f"{URL}/transcripts/s-r-on-2")).text == "said in r-on-2"
    for refused in ("s-r-unexposed", "s-r-on-1"):  # a run of no arm, one not listed
        assert (await client.get(f"{URL}/transcripts/{refused}")).status_code == HTTPStatus.NOT_FOUND


async def test_the_transcripts_left_out_are_never_every_one_of_a_run(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _chat_and_steps(app)
    async with app.state.sessions() as session:
        session.add(Step(id="s-second", run_id="r-default", stage_id="review", executor="agent", transcript_ref="x"))
        await session.commit()
    monkeypatch.setattr(results_files, "MAX_TRANSCRIPTS", 3)

    runs = (await client.get(URL)).json()["runs"]

    assert {run["id"]: (len(run["steps"]), run["steps_left_out"]) for run in runs} == {
        "r-default": (1, 1),
        "r-on-2": (1, 0),
        "r-on-1": (1, 0),
    }
