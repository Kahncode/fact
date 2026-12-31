"""
A scoring run's reads and writes: its scored runs' facts (`GET /runner/runs/{id}/score-targets`) and their scores.

Each target says where its run's result is: a dry run's bundles on their bases, a live run's PRs' heads; and holds its
task's text and its agent steps' answers, whole. Scores are
written on the scored run, naming the scorer, its version and the scoring run; the scoring run's cost stays its own.
"""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus

import pytest
from fact.core.models import Run, Step
from fact.core.task_mirror_models import MirroredTask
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
    pr = {"repo": "Kahncode/fact", "number": 7, "head_sha": HEAD}
    await _output(client, live, "change_set", "change_set", {"prs": [pr]})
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
    assert targets[0]["results"] == [{"full_name": "Kahncode/fact", "head": HEAD, "base": None, "bundle": None}]
    assert targets[1]["results"] == [{"full_name": "acme/app", "head": None, "base": BASE, "bundle": bundle}]

    score = [{"name": "quality", "value": 0.5, "scorer": "judge", "scorer_version": "cfg-1", "note": "fine"}]
    written = await client.put(f"/api/v1/runs/{dry}/scores", json=score, headers=token)
    assert written.status_code == HTTPStatus.OK, written.text
    assert [(s["scorer"], s["scorer_version"], s["scoring_run_id"]) for s in written.json()] == [
        ("judge", "cfg-1", scoring)
    ]
    runs = {r["id"]: r for r in (await client.get("/api/v1/runs", params={"project": "fact"})).json()}
    assert float(runs[dry]["cost_usd"]) == 0  # the scoring run's cost is its own, never the scored run's


@pytest.mark.parametrize("task_key", ["gh:acme/app#4", "fact:fact/bench-1"])
async def test_a_target_has_its_tasks_text_and_its_agent_steps_answers(
    app: FastAPI, client: AsyncClient, task_key: str
) -> None:
    scored, other = await _run(client, "wf-1", task_key=task_key), await _run(client, "wf-2", task_key=task_key)
    scoring = await _run(client, "wf-s", task_key="fact:fact/scorer-judge", workflow_type="scorer-judge")
    body = f"{'Long. ' * 20_000}\n\n## Acceptance criteria\n\n- [ ] It works\n- [x] It is tested\n"
    answer = {"criteria": [], "findings": [{"severity": "low", "file": "", "line": None, "message": "m" * 5000}]}
    start = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
    run_end = start + timedelta(hours=5)

    def step(stage: str, attempt: int, minute: int, ended_at: datetime, **fields: object) -> Step:
        started_at = start + timedelta(minutes=minute)
        times = {"queued_at": started_at, "started_at": started_at, "ended_at": ended_at}
        return Step(run_id=scored, stage_id=stage, attempt=attempt, **({"executor": "agent"} | times | fields))

    async with app.state.sessions() as session:
        row = await session.get(Run, scoring)
        assert row is not None
        row.scores_runs, row.trigger, row.dry = [scored, other], "score", True
        session.add(MirroredTask(key=task_key, project="fact", title="Do it", body=body))
        session.add_all(
            [
                step("implement", 1, 0, run_end),  # its worker died: closed with the run
                step("implement", 2, 10, start + timedelta(minutes=30)),
                step("test", 1, 30, start + timedelta(minutes=31), executor="shell", outputs={"exit_code": 0}),
                step("review", 1, 31, start + timedelta(minutes=40), outputs=answer),
                step("fix", 1, 40, start + timedelta(minutes=41), outcome="failed_error", outputs={"error": "boom"}),
            ]
        )
        await session.commit()
    token = await _token(client, scoring, "wf-s")

    read = await client.get(f"/api/v1/runner/runs/{scoring}/score-targets", params={"scored": scored}, headers=token)

    assert read.status_code == HTTPStatus.OK, read.text
    (target,) = read.json()
    assert (target["run_id"], target["task_title"], target["task_body"]) == (scored, "Do it", body)
    assert target["acceptance_criteria"] == ["It works", "It is tested"]
    assert [(s["stage_id"], s["seconds"], s["answer"]) for s in target["steps"]] == [
        ("implement", 600, None),  # over by its next attempt's start, never the run's end
        ("implement", 1200, None),
        ("test", 60, None),
        ("review", 540, answer),
        ("fix", 60, None),  # why it failed is no answer
    ]


async def test_score_targets_are_empty_for_a_run_that_scores_nothing(client: AsyncClient) -> None:
    run_id = await _run(client, "wf-plain")
    token = await _token(client, run_id, "wf-plain")

    read = await client.get(f"/api/v1/runner/runs/{run_id}/score-targets", headers=token)

    assert read.status_code == HTTPStatus.OK
    assert read.json() == []
