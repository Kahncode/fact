from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http import HTTPStatus
from typing import Any

import pytest
from fact.api.run_totals import lock_run
from fact.core.models import Run
from fastapi import FastAPI
from httpx import AsyncClient
from run_records_env import RUN, _make_run
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError

T0 = datetime(2026, 1, 1, tzinfo=UTC)


async def _make_step(
    client: AsyncClient, run_id: str, stage: str = "implement", attempt: int = 1, name: str | None = None
) -> dict[str, Any]:
    body = {
        "stage_id": stage,
        "name": name,
        "executor": "agent",
        "attempt": attempt,
        "queued_at": T0.isoformat(),
        "started_at": (T0 + timedelta(seconds=1)).isoformat(),
        "harness": "claude",
        "model": "sonnet",
    }
    response = await client.post(f"/api/v1/runs/{run_id}/steps", json=body)
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()


async def _finish(client: AsyncClient, step_id: str, seconds: int, cost: str | None, **extra: object) -> None:
    body = {
        "status": "finished",
        "outcome": "passed",
        "ended_at": (T0 + timedelta(seconds=1 + seconds)).isoformat(),
        "tokens_in": 100,
        "tokens_out": 10,
        "cost_usd": cost,
        **extra,
    }
    response = await client.patch(f"/api/v1/steps/{step_id}", json=body)
    assert response.status_code == HTTPStatus.OK, response.text


async def test_create_and_get_run(client: AsyncClient) -> None:
    run = await _make_run(client)
    assert run["status"] == "queued"
    assert Decimal(run["cost_usd"]) == 0
    detail = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    assert detail["task_key"] == "M1-03"
    assert detail["steps"] == []


async def test_create_run_errors(client: AsyncClient) -> None:
    await _make_run(client)
    duplicate = await client.post("/api/v1/run-records", json=RUN)
    assert duplicate.status_code == HTTPStatus.CONFLICT
    unknown = await client.post("/api/v1/run-records", json={**RUN, "workflow_id": "wf-2", "project": "nope"})
    assert unknown.status_code == HTTPStatus.NOT_FOUND


async def test_patch_run(client: AsyncClient) -> None:
    run = await _make_run(client)
    response = await client.patch(
        f"/api/v1/runs/{run['id']}",
        json={"status": "finished", "outcome": "succeeded", "ended_at": T0.isoformat()},
    )
    assert response.status_code == HTTPStatus.OK
    assert response.json()["status"] == "finished"
    assert response.json()["outcome"] == "succeeded"


async def test_steps_lifecycle_and_order(client: AsyncClient) -> None:
    run = await _make_run(client)
    step = await _make_step(client, run["id"], name="implement")
    assert step["status"] == "running"
    await _make_step(client, run["id"], stage="tests")
    log_ref = f"runs/{run['id']}/implement/1/output.log"
    await _finish(client, step["id"], 5, "0.10", log_ref=log_ref, outputs={"k": 1})
    detail = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    assert [(s["stage_id"], s["name"]) for s in detail["steps"]] == [("implement", "implement"), ("tests", None)]
    assert detail["steps"][0]["outcome"] == "passed"
    assert detail["steps"][0]["log_ref"] == log_ref
    assert detail["steps"][0]["outputs"] == {"k": 1}


async def test_a_retried_step_takes_over_its_row_and_ends_with_the_retry_outcome(client: AsyncClient) -> None:
    run = await _make_run(client)
    first = await _make_step(client, run["id"])  # its worker died before finishing it
    retry = await client.post(
        f"/api/v1/runs/{run['id']}/steps",
        json={
            "stage_id": "implement",
            "executor": "agent",
            "attempt": 1,
            "started_at": (T0 + timedelta(minutes=5)).isoformat(),
        },
    )
    assert retry.status_code == HTTPStatus.OK, retry.text
    assert retry.json()["id"] == first["id"]
    assert retry.json()["status"] == "running"
    await _finish(client, first["id"], 400, "0.10", outcome="failed_checks")
    steps = (await client.get(f"/api/v1/runs/{run['id']}")).json()["steps"]
    assert [(s["status"], s["outcome"]) for s in steps] == [("finished", "failed_checks")]


async def test_a_finished_run_closes_the_steps_left_running(client: AsyncClient) -> None:
    run = await _make_run(client)
    stuck = await _make_step(client, run["id"], stage="implement")
    done = await _make_step(client, run["id"], stage="review")
    await _finish(client, done["id"], 10, "0.10")
    end = T0 + timedelta(minutes=1)
    response = await client.patch(
        f"/api/v1/runs/{run['id']}", json={"status": "finished", "outcome": "failed", "ended_at": end.isoformat()}
    )
    assert response.status_code == HTTPStatus.OK, response.text
    steps = {s["id"]: s for s in (await client.get(f"/api/v1/runs/{run['id']}")).json()["steps"]}
    assert (steps[stuck["id"]]["status"], steps[stuck["id"]]["outcome"]) == ("finished", "failed_error")
    assert datetime.fromisoformat(steps[stuck["id"]]["ended_at"]).replace(tzinfo=UTC) == end
    assert steps[done["id"]]["outcome"] == "passed"


async def test_totals_after_two_finished_steps(client: AsyncClient) -> None:
    run = await _make_run(client)
    one = await _make_step(client, run["id"], stage="implement")
    two = await _make_step(client, run["id"], stage="review")
    await _finish(client, one["id"], 10, "0.10")
    await _finish(client, two["id"], 20, "0.25", wait_seconds=5)
    detail = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    assert Decimal(detail["cost_usd"]) == Decimal("0.35")
    assert detail["machine_seconds"] == 25  # noqa: PLR2004
    assert detail["human_wait_seconds"] == 5  # noqa: PLR2004
    assert detail["tokens_in"] == 200  # noqa: PLR2004
    assert detail["tokens_out"] == 20  # noqa: PLR2004


@pytest.mark.usefixtures("postgres_only")
async def test_a_locked_run_cannot_be_taken_by_another_writer_until_the_first_commits(
    app: FastAPI, client: AsyncClient
) -> None:
    # Two writers finishing steps of one run at once each sum the run's steps under `lock_run` (`fact.api.run_totals`);
    # that interleaving cannot be forced from a test, so it is reviewed. This checks the lock it relies on.
    run_id = (await _make_run(client))["id"]
    take = select(Run.id).where(Run.id == run_id).with_for_update(nowait=True)
    async with app.state.sessions() as first, app.state.sessions() as second:
        assert await lock_run(first, run_id)
        with pytest.raises(DBAPIError, match="could not obtain lock"):
            await second.scalar(take)
        await second.rollback()
        await first.commit()
        assert await second.scalar(take) == run_id


async def test_unknown_ids_return_404(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/runs/nope")).status_code == HTTPStatus.NOT_FOUND
    assert (await client.patch("/api/v1/runs/nope", json={})).status_code == HTTPStatus.NOT_FOUND
    step_body = {"stage_id": "s", "executor": "agent"}
    assert (await client.post("/api/v1/runs/nope/steps", json=step_body)).status_code == HTTPStatus.NOT_FOUND
    assert (await client.patch("/api/v1/steps/nope", json={})).status_code == HTTPStatus.NOT_FOUND


async def test_a_step_refs_only_files_of_its_own_run(client: AsyncClient) -> None:
    run, other = await _make_run(client), await _make_run(client, workflow_id="wf-2")
    step = await _make_step(client, run["id"])
    for ref in (f"runs/{other['id']}/transcript.jsonl", f"runs/{other['id']}/handoff.md", f"runs/{run['id']}x/a.log"):
        for field in ("log_ref", "transcript_ref", "changes_ref"):
            response = await client.patch(f"/api/v1/steps/{step['id']}", json={field: ref})
            assert response.status_code == HTTPStatus.UNPROCESSABLE_CONTENT, (field, ref)
    detail = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    assert [detail["steps"][0][f] for f in ("log_ref", "transcript_ref", "changes_ref")] == [None, None, None]
    own = f"runs/{run['id']}/{step['stage_id']}/1/changes.json"  # a writing step's: what it changed
    assert (await client.patch(f"/api/v1/steps/{step['id']}", json={"changes_ref": own})).json()["changes_ref"] == own


async def test_null_in_patch_is_ignored_for_required_fields(client: AsyncClient) -> None:
    run = await _make_run(client)
    step = await _make_step(client, run["id"])
    await _finish(client, step["id"], 5, "0.10")
    response = await client.patch(f"/api/v1/steps/{step['id']}", json={"wait_seconds": None, "tokens_in": None})
    assert response.status_code == HTTPStatus.OK
    assert Decimal(response.json()["cost_usd"]) == Decimal("0.10")
    assert response.json()["tokens_in"] == 100  # noqa: PLR2004
    assert (await client.patch(f"/api/v1/runs/{run['id']}", json={"status": None})).status_code == HTTPStatus.OK


async def test_totals_drop_step_that_leaves_finished(client: AsyncClient) -> None:
    run = await _make_run(client)
    step = await _make_step(client, run["id"])
    await _finish(client, step["id"], 5, "0.10")
    await client.patch(f"/api/v1/steps/{step['id']}", json={"status": "running"})
    detail = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    assert Decimal(detail["cost_usd"]) == 0


async def test_an_unreported_cost_stays_null_and_is_counted_not_guessed(client: AsyncClient) -> None:
    run = await _make_run(client)
    known = await _make_step(client, run["id"], stage="implement")
    cut = await _make_step(client, run["id"], stage="review")
    cache = {"cache_read_tokens": 60, "cache_write_tokens": 30}
    await _finish(client, known["id"], 10, "0.10", **cache)
    await _finish(client, cut["id"], 10, None, usage_partial=True, **cache)
    detail = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    steps = {s["stage_id"]: s for s in detail["steps"]}
    assert steps["review"]["cost_usd"] is None
    assert steps["review"]["usage_partial"] is True
    assert Decimal(detail["cost_usd"]) == Decimal("0.10")
    assert detail["cost_unknown_steps"] == 1
    assert (detail["cache_read_tokens"], detail["cache_write_tokens"]) == (120, 60)


@pytest.mark.parametrize(
    ("used", "cost", "unknown"),
    [
        ({"cost_usd": None}, "0", 0),  # it ran no model: no cost to know
        ({"cost_usd": None, "served_model": "acme/judge", "tokens_in": 1200}, "0", 1),
        ({"cost_usd": "0.0004", "served_model": "acme/judge", "tokens_in": 1200}, "0.0004", 0),
    ],
    ids=["no-model", "unknown", "known"],
)
async def test_a_step_without_a_harness_owes_a_cost_once_it_ran_a_model(
    client: AsyncClient, used: dict[str, Any], cost: str, unknown: int
) -> None:
    run = await _make_run(client)
    body = {"stage_id": "classifier", "executor": "shell", "started_at": T0.isoformat()}
    step = (await client.post(f"/api/v1/runs/{run['id']}/steps", json=body)).json()
    assert step["cost_usd"] is None
    await client.patch(f"/api/v1/steps/{step['id']}", json={"status": "finished", **used})
    detail = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    assert (Decimal(detail["cost_usd"]), detail["cost_unknown_steps"]) == (Decimal(cost), unknown)


async def test_a_step_records_the_instructions_its_session_received(client: AsyncClient) -> None:
    run = await _make_run(client)
    step = await _make_step(client, run["id"])
    given = {"author": "ada", "at": T0.isoformat(), "source": "next_run", "delivery": "context", "text": "a\n  b"}
    taken = {**given, "source": "add_instruction", "delivery": "running_session", "text": "use the fixture"}
    assert step["instructions"] is None  # none received

    await client.patch(f"/api/v1/steps/{step['id']}", json={"inputs": {"prompt": "implement"}, "instructions": [given]})
    response = await client.patch(f"/api/v1/steps/{step['id']}", json={"instructions": [given, taken]})  # replaces

    assert response.status_code == HTTPStatus.OK, response.text
    (shown,) = (await client.get(f"/api/v1/runs/{run['id']}")).json()["steps"]
    assert [(i["source"], i["delivery"], i["text"]) for i in shown["instructions"]] == [
        ("next_run", "context", "a\n  b"),
        ("add_instruction", "running_session", "use the fixture"),
    ]
    assert shown["inputs"] == {"prompt": "implement"}
