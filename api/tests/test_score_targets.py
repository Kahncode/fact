"""
A scoring run's reads and writes: its scored runs' facts (`GET /runner/runs/{id}/score-targets`) and their scores.

Each target says where its run's result is: a dry run's bundles on their bases, a live run's PRs' heads. Scores are
written on the scored run, naming the scorer, its version and the scoring run; the scoring run's cost stays its own.
"""

from http import HTTPStatus

from fact.core.models import Run
from fastapi import FastAPI
from httpx import AsyncClient

RUN = {"workflow_id": "wf-1", "project": "fact", "task_key": "M1-03", "workflow_type": "standard"}
HEAD, BASE = "a" * 40, "b" * 40


async def _run(client: AsyncClient, workflow_id: str, **fields: str) -> str:
    body = {**RUN, "workflow_id": workflow_id, **fields}
    return (await client.post("/api/v1/run-records", json=body)).json()["id"]


async def _token(client: AsyncClient, run_id: str, workflow_id: str) -> dict[str, str]:
    body = {"project": "fact", "workflow_id": workflow_id}
    issued = await client.post(f"/api/v1/runner/runs/{run_id}/run-token", json=body)
    assert issued.status_code == HTTPStatus.OK, issued.text
    return {"Authorization": f"Bearer {issued.json()['token']}"}


async def _output(client: AsyncClient, run_id: str, key: str, output_type: str, data: dict[str, object]) -> None:
    body = {"output_type": output_type, "data": data}
    assert (await client.put(f"/api/v1/runs/{run_id}/outputs/{key}", json=body)).status_code == HTTPStatus.OK


async def test_score_targets_say_where_each_runs_result_is_and_scores_name_the_scoring_run(
    app: FastAPI, client: AsyncClient
) -> None:
    dry, live = await _run(client, "wf-dry"), await _run(client, "wf-live")
    bundle = f"runs/{dry}/result/acme.app.bundle"
    await _output(client, dry, "result", "result", {"bundles": {"acme/app": bundle}, "bases": {"acme/app": BASE}})
    await _output(client, live, "change_set", "change_set", {"prs": [{"repo": "acme/app", "head_sha": HEAD}]})
    scoring = await _run(client, "wf-s", task_key="fact:fact/scorer-judge", workflow_type="scorer-judge")
    async with app.state.sessions() as session:
        row = await session.get(Run, scoring)
        assert row is not None
        row.scores_runs, row.trigger, row.dry = [live, dry], "score", True
        await session.commit()
    token = await _token(client, scoring, "wf-s")

    read = await client.get(f"/api/v1/runner/runs/{scoring}/score-targets", headers=token)

    assert read.status_code == HTTPStatus.OK, read.text
    targets = read.json()
    assert [t["run_id"] for t in targets] == [live, dry]
    assert targets[0]["results"] == [{"full_name": "acme/app", "head": HEAD, "base": None, "bundle": None}]
    assert targets[1]["results"] == [{"full_name": "acme/app", "head": None, "base": BASE, "bundle": bundle}]

    score = [{"name": "quality", "value": 0.5, "scorer": "judge", "scorer_version": "cfg-1", "note": "fine"}]
    written = await client.put(f"/api/v1/runs/{dry}/scores", json=score, headers=token)
    assert written.status_code == HTTPStatus.OK, written.text
    assert [(s["scorer"], s["scorer_version"], s["scoring_run_id"]) for s in written.json()] == [
        ("judge", "cfg-1", scoring)
    ]
    runs = {r["id"]: r for r in (await client.get("/api/v1/runs", params={"project": "fact"})).json()}
    assert float(runs[dry]["cost_usd"]) == 0  # the scoring run's cost is its own, never the scored run's


async def test_score_targets_are_empty_for_a_run_that_scores_nothing(client: AsyncClient) -> None:
    run_id = await _run(client, "wf-plain")
    token = await _token(client, run_id, "wf-plain")

    read = await client.get(f"/api/v1/runner/runs/{run_id}/score-targets", headers=token)

    assert read.status_code == HTTPStatus.OK
    assert read.json() == []
