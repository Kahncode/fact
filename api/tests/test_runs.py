import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http import HTTPStatus
from typing import Any

import pytest
from fact.api.run_totals import lock_run, recompute_totals
from fact.core.enums import StepOutcome, StepStatus
from fact.core.models import Run, Step
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text

T0 = datetime(2026, 1, 1, tzinfo=UTC)
RUN = {
    "workflow_id": "wf-1",
    "project": "fact",
    "task_key": "M1-03",
    "workflow_type": "task",
    "complexity": "standard",
    "worker_version": "0.1",
    "home_sha": "abc123",
}


async def _make_run(client: AsyncClient, **overrides: str) -> dict[str, Any]:
    response = await client.post("/api/v1/run-records", json={**RUN, **overrides})
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()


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


async def _wait_until_blocked(app: FastAPI, holder: int, writer: asyncio.Task[None]) -> None:
    """
    Return once a backend waits on a lock the backend `holder` holds; fail at once if `writer` ends first.

    Postgres sends no signal when a backend starts to wait, so this polls, as its own isolation tester does. A writer
    that ended without waiting (an error, a lock it never took) fails with its own exception, not a timeout.
    """
    blocked = text("SELECT count(*) FROM pg_stat_activity WHERE CAST(:holder AS integer) = ANY(pg_blocking_pids(pid))")
    # pg_stat_activity is read once per transaction: each poll ends its own to see the second writer arrive. A slow
    # runner can take seconds to get the second request to its lock, hence a deadline, not a count of polls.
    deadline = asyncio.get_running_loop().time() + 15
    async with app.state.sessions() as session:
        while asyncio.get_running_loop().time() < deadline:
            if writer.done():
                await writer  # raises the writer's own failure
                pytest.fail("the second writer finished without waiting on the run")
            found = await session.scalar(blocked, {"holder": holder})
            await session.rollback()
            if found:
                return
            await asyncio.sleep(0.01)
    writer.cancel()
    pytest.fail("the second writer never waited on the run")


@pytest.mark.usefixtures("postgres_only")
async def test_totals_of_two_steps_finishing_at_once_count_both(app: FastAPI, client: AsyncClient) -> None:
    run = await _make_run(client)
    one = await _make_step(client, run["id"], stage="implement")
    two = await _make_step(client, run["id"], stage="review")
    async with app.state.sessions() as first:  # a writer finishing `one`, holding the run until it commits
        assert await lock_run(first, run["id"])
        holder = await first.scalar(text("SELECT pg_backend_pid()"))
        step = await first.get(Step, one["id"])
        assert step is not None
        step.status, step.outcome, step.ended_at = StepStatus.FINISHED, StepOutcome.PASSED, T0 + timedelta(seconds=11)
        step.tokens_in = 100
        await first.flush()
        await recompute_totals(first, await first.get(Run, run["id"]))  # type: ignore[arg-type]
        second = asyncio.create_task(_finish(client, two["id"], 20, "0.25"))
        await _wait_until_blocked(app, holder, second)  # the second writer is parked on the run's lock
        await first.commit()
    await second
    detail = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    assert detail["tokens_in"] == 200  # noqa: PLR2004
    assert detail["machine_seconds"] == 30  # noqa: PLR2004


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
        for field in ("log_ref", "transcript_ref"):
            response = await client.patch(f"/api/v1/steps/{step['id']}", json={field: ref})
            assert response.status_code == HTTPStatus.UNPROCESSABLE_CONTENT, (field, ref)
    detail = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    assert (detail["steps"][0]["log_ref"], detail["steps"][0]["transcript_ref"]) == (None, None)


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


async def test_a_step_without_a_harness_has_no_cost(client: AsyncClient) -> None:
    run = await _make_run(client)
    body = {"stage_id": "checks", "executor": "shell", "started_at": T0.isoformat()}
    step = (await client.post(f"/api/v1/runs/{run['id']}/steps", json=body)).json()
    assert step["cost_usd"] is None
    await client.patch(f"/api/v1/steps/{step['id']}", json={"status": "finished", "cost_usd": None})
    detail = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    assert detail["cost_unknown_steps"] == 0  # only agent steps owe a cost
    assert Decimal(detail["cost_usd"]) == 0


async def test_the_run_page_gets_its_links_its_prs_and_the_handoff_note(client: AsyncClient) -> None:
    run = await _make_run(client, workflow_id="run-gh-12-1", task_key="gh:o/r#12")
    detail = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    assert detail["task_url"] == "https://github.com/o/r/issues/12"
    assert detail["temporal_url"].endswith("/workflows/run-gh-12-1")
    assert detail["handoff_ref"] is None  # not stopped: no note
    assert detail["prs"] == []

    pr = {"repo": "o/r", "number": 7, "url": "https://github.com/o/r/pull/7"}
    output = {"output_type": "change_set", "state": "open", "url": pr["url"], "data": {"prs": [pr]}}
    await client.put(f"/api/v1/runs/{run['id']}/outputs/change_set", json=output)
    note = f"runs/{run['id']}/handoff.md"
    assert (await client.put(f"/api/v1/artifacts/{note}", content=b"# Handoff")).status_code == HTTPStatus.NO_CONTENT

    detail = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    assert detail["handoff_ref"] == note
    assert detail["prs"] == [{**pr, "state": "open", "merge_review": None}]


async def test_the_run_page_gets_what_the_run_needs_from_a_person(client: AsyncClient) -> None:
    run = await _make_run(client)
    assert (await client.get(f"/api/v1/runs/{run['id']}")).json()["needs"] is None
    for notification_type, key in (
        ("run_finished", "run_finished"),
        ("gate_waiting", "gate:needs_human-1"),
    ):  # one only informs
        body = {
            "run_id": run["id"],
            "notification_type": notification_type,
            "title": notification_type,
            "dedupe_key": f"{run['id']}:{key}",
        }
        assert (await client.post("/api/v1/notifications", json=body)).status_code == HTTPStatus.CREATED

    needs = (await client.get(f"/api/v1/runs/{run['id']}")).json()["needs"]

    assert (needs["notification_type"], needs["gate_id"]) == (
        "gate_waiting",
        "needs_human-1",
    )  # answered in place, by its id


async def test_an_internal_task_has_no_tracker_link(client: AsyncClient) -> None:
    run = await _make_run(client, task_key="fact:fact/nightly")
    assert (await client.get(f"/api/v1/runs/{run['id']}")).json()["task_url"] is None
