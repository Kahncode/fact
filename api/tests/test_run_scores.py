"""A run's scores: written by the service or a run token of its project's run, replaced when written again, read back."""

from http import HTTPStatus

import pytest
from fact.api.routers import run_scores
from fact.api.run_schemas import ScoreIn
from fact.core.score_models import RunScore
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

RUN = {"workflow_id": "wf-1", "project": "fact", "task_key": "M1-03", "workflow_type": "standard"}


async def _run(client: AsyncClient, workflow_id: str, project: str = "fact") -> str:
    body = {**RUN, "workflow_id": workflow_id, "project": project}
    return (await client.post("/api/v1/run-records", json=body)).json()["id"]


async def _run_token(client: AsyncClient, run_id: str, workflow_id: str) -> dict[str, str]:
    body = {"project": "fact", "workflow_id": workflow_id}
    issued = await client.post(f"/api/v1/runner/runs/{run_id}/run-token", json=body)
    assert issued.status_code == HTTPStatus.OK, issued.text
    return {"Authorization": f"Bearer {issued.json()['token']}"}


async def test_scores_written_again_replace_those_of_the_same_name_scorer_and_version(client: AsyncClient) -> None:
    run_id = await _run(client, "wf-1")
    url = f"/api/v1/runs/{run_id}/scores"
    judged = {"name": "quality", "value": 0.5, "scorer": "judge", "scorer_version": "v1", "note": "terse"}
    lines = {"name": "lines", "value": 42}
    assert (await client.put(url, json=[judged, lines])).status_code == HTTPStatus.OK

    await client.put(url, json=[{**judged, "value": 0.75, "note": "better"}, {**judged, "scorer_version": "v2"}])
    read = await client.get(url)

    assert read.status_code == HTTPStatus.OK
    scores = [(s["name"], s["scorer_version"], s["value"], s["note"]) for s in read.json()]
    assert scores == [("lines", None, 42, None), ("quality", "v1", 0.75, "better"), ("quality", "v2", 0.5, "terse")]


async def test_a_score_written_at_the_same_moment_updates_the_row_that_won(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"/api/v1/runs/{await _run(client, 'wf-1')}/scores"
    judged = {"name": "quality", "value": 0.5, "scorer": "judge", "scorer_version": "v1"}
    find, raced = run_scores._score, []  # noqa: SLF001 - the read the race slips behind

    async def find_then_beaten(session: AsyncSession, run_id: str, score: ScoreIn) -> RunScore | None:
        row = await find(session, run_id, score)
        if not raced:  # the other writer commits the same score between this one's read and its insert
            raced.append(True)
            assert (await client.put(url, json=[judged])).status_code == HTTPStatus.OK
        return row

    monkeypatch.setattr(run_scores, "_score", find_then_beaten)
    beaten = await client.put(url, json=[{**judged, "value": 0.75}])

    assert beaten.status_code == HTTPStatus.OK, beaten.text
    assert [s["value"] for s in beaten.json()] == [0.75]


async def test_a_run_token_scores_its_projects_runs_and_none_of_another_project(client: AsyncClient) -> None:
    scoring, scored, elsewhere = (
        await _run(client, "wf-s"),
        await _run(client, "wf-a"),
        await _run(client, "wf-r", "remote"),
    )
    token = await _run_token(client, scoring, "wf-s")
    score = [{"name": "quality", "value": 1, "scorer": "judge", "scoring_run_id": "someone-else"}]

    own = await client.put(f"/api/v1/runs/{scored}/scores", json=score, headers=token)
    other = await client.put(f"/api/v1/runs/{elsewhere}/scores", json=score, headers=token)
    unknown = await client.put("/api/v1/runs/nope/scores", json=score)

    assert own.status_code == HTTPStatus.OK, own.text
    assert [s["scoring_run_id"] for s in own.json()] == [scoring]  # the token's run wrote it
    assert other.status_code == HTTPStatus.FORBIDDEN
    assert (await client.get(f"/api/v1/runs/{elsewhere}/scores")).json() == []
    assert unknown.status_code == HTTPStatus.NOT_FOUND
