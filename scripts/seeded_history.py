"""
The seeded API's run history, for the Playwright scenarios of a workflow's Insights dashboard.

Finished runs of workflow `standard` over two versions, ended on past days of the 30-day window with days between
without a run: v1 (implement, review, wait for review) from 20 to 14 days ago, then v2 (implement, checks looping back
to implement, wait for review: the loop run's and the live run's stages) from 12 to 8 days ago. So the dashboard has
a version line for each, a stage new in v2 (Checks), one only v1 had (Review), repeated attempts, costs that vary by
day (each run's agent minutes at its own price), a cost a step did not report and time waiting for a person (on
`wait_for_review`). None is within the last 7 days, so Home's numbers keep to
the other seeded runs, created yesterday. The oldest is the run of the fake GitHub's done issue, its PR merged: the one task that can be
added to the benchmarks. Each run is recorded through the API as the worker would, then its `created_at` is moved to its
start and its output's times to its end, which the API never sets from outside.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any

import httpx
from fact.core.models import Run, RunOutputRow
from seeded_github import DONE_ISSUE, HEAD_SHA, TASKS_REPO
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

V1_MANIFEST = [
    {"id": "implement", "label": "Implement", "executor": "agent"},
    {"id": "review", "label": "Review", "executor": "agent"},
    {"id": "wait_for_review", "label": "Wait for review", "executor": "gate"},
]
V2_MANIFEST = [
    {"id": "implement", "label": "Implement", "executor": "agent"},
    {
        "id": "checks",
        "label": "Checks",
        "executor": "shell",
        "loops_to": "implement",
        "description": "Runs the repository's checks on the change.",
    },
    {"id": "wait_for_review", "label": "Wait for review", "executor": "gate"},
]
EXECUTORS = {stage["id"]: stage["executor"] for stage in V1_MANIFEST + V2_MANIFEST}

MERGED_PR = {
    "repo": TASKS_REPO,
    "number": 6,
    "url": f"https://github.com/{TASKS_REPO}/pull/6",
    "head_sha": HEAD_SHA,
}


@dataclass(frozen=True)
class HistoryRun:
    days_ago: int
    outcome: str
    stages: list[tuple[str, list[int]]]  # each stage with its attempts' minutes, in order
    wait_minutes: int = 0  # waiting for a person's review, at the end
    cost_unknown: bool = False  # its first agent step reported no cost
    usd_per_minute: float = 0.09  # what a minute of its agent steps costs
    issue: int | None = None  # the issue of the fake GitHub it did, its PR merged; None: a task of its own


HISTORY: list[tuple[list[dict[str, str]], list[HistoryRun]]] = [
    (
        V1_MANIFEST,
        [
            HistoryRun(
                20,
                "succeeded",
                [("implement", [30]), ("review", [8])],
                wait_minutes=180,
                usd_per_minute=0.12,
                issue=DONE_ISSUE,
            ),
            HistoryRun(18, "succeeded", [("implement", [25, 15]), ("review", [10])], wait_minutes=60),
            HistoryRun(18, "needs_human", [("implement", [40]), ("review", [12, 9])], usd_per_minute=0.15),
            HistoryRun(14, "succeeded", [("implement", [35]), ("review", [7])], wait_minutes=240, usd_per_minute=0.06),
        ],
    ),
    (
        V2_MANIFEST,
        [
            HistoryRun(12, "succeeded", [("implement", [20]), ("checks", [3])], wait_minutes=90),
            HistoryRun(11, "succeeded", [("implement", [18, 6]), ("checks", [3, 2])], wait_minutes=30),
            HistoryRun(11, "succeeded", [("implement", [15]), ("checks", [2])], wait_minutes=45, cost_unknown=True),
            HistoryRun(
                9, "succeeded", [("implement", [22, 8, 5]), ("checks", [3, 3, 2])], wait_minutes=20, usd_per_minute=0.14
            ),
            HistoryRun(8, "succeeded", [("implement", [16]), ("checks", [2])], wait_minutes=15, usd_per_minute=0.05),
        ],
    ),
]


async def _send(client: httpx.AsyncClient, method: str, url: str, body: dict[str, Any]) -> Any:  # noqa: ANN401
    response = await client.request(method, url, json=body)
    if response.status_code not in {HTTPStatus.OK, HTTPStatus.CREATED}:
        msg = f"{method} {url} answered {response.status_code}: {response.text}"
        raise RuntimeError(msg)
    return response.json()


def _attempts(run: HistoryRun) -> list[tuple[str, int, int]]:
    """Each attempt as (stage, attempt, minutes), in the order they ran: a loop runs implement then checks again."""
    rounds = max(len(minutes) for _, minutes in run.stages)
    order = []
    for index in range(rounds):
        order += [(stage, index + 1, minutes[index]) for stage, minutes in run.stages if index < len(minutes)]
    return order


def _usage(minutes: int, usd_per_minute: float, *, unknown: bool) -> dict[str, Any]:
    return {
        "tokens_in": 40 * minutes,
        "tokens_out": 900 * minutes,
        "cache_read_tokens": 30_000 * minutes,
        "cache_write_tokens": 2_000 * minutes,
        "cost_usd": None if unknown else f"{usd_per_minute * minutes:.2f}",
    }


def _harness(stage: str) -> dict[str, str]:
    """Return an agent step's harness and model, so a cost it did not report is unknown, never 0."""
    return {"harness": "claude-code", "model": "opus"} if EXECUTORS[stage] == "agent" else {}


async def _seed_run(
    client: httpx.AsyncClient, project: str, key: str, manifest: list[dict[str, str]], run: HistoryRun
) -> tuple[str, datetime]:
    today = datetime.now(UTC).replace(hour=9, minute=0, second=0, microsecond=0)
    start = today - timedelta(days=run.days_ago)
    task_key = f"task:{key}" if run.issue is None else f"gh:{TASKS_REPO}#{run.issue}"
    body = {"project": project, "workflow_type": "standard", "workflow_id": key, "task_key": task_key}
    created = await _send(client, "POST", "/api/v1/run-records", body)
    await _send(
        client, "PATCH", f"/api/v1/runs/{created['id']}", {"manifest": manifest, "started_at": start.isoformat()}
    )
    ended = await _steps(client, created["id"], start, run)
    if run.issue is not None:
        change_set = {"output_type": "change_set", "state": "merged", "data": {"prs": [MERGED_PR]}}
        await _send(client, "PUT", f"/api/v1/runs/{created['id']}/outputs/change_set", change_set)
    finished = {"status": "finished", "outcome": run.outcome, "ended_at": ended.isoformat()}
    await _send(client, "PATCH", f"/api/v1/runs/{created['id']}", finished)
    return created["id"], start


async def _steps(client: httpx.AsyncClient, run_id: str, start: datetime, run: HistoryRun) -> datetime:
    """Record the run's steps one after the other from `start`; return when the last one ended."""
    at, unknown = start, run.cost_unknown
    attempts = _attempts(run)
    for stage, number, minutes in attempts:
        retried = any(s == stage and n > number for s, n, _ in attempts)
        outcome = "failed_checks" if stage == "checks" and retried else "passed"
        step = await _send(
            client,
            "POST",
            f"/api/v1/runs/{run_id}/steps",
            {
                "stage_id": stage,
                "executor": EXECUTORS[stage],
                "attempt": number,
                "started_at": at.isoformat(),
                **_harness(stage),
            },
        )
        at += timedelta(minutes=minutes)
        usage = _usage(minutes, run.usd_per_minute, unknown=unknown) if EXECUTORS[stage] == "agent" else {}
        unknown = unknown and EXECUTORS[stage] != "agent"  # only the first agent step reported no cost
        done = {"status": "finished", "outcome": outcome, "ended_at": at.isoformat(), **usage}
        await _send(client, "PATCH", f"/api/v1/steps/{step['id']}", done)
    if run.wait_minutes:
        body = {"stage_id": "wait_for_review", "executor": "gate", "started_at": at.isoformat()}
        step = await _send(client, "POST", f"/api/v1/runs/{run_id}/steps", body)
        at += timedelta(minutes=run.wait_minutes)
        done = {
            "status": "finished",
            "outcome": "passed",
            "ended_at": at.isoformat(),
            "wait_seconds": run.wait_minutes * 60,
        }
        await _send(client, "PATCH", f"/api/v1/steps/{step['id']}", done)
    return at


async def seed_history(client: httpx.AsyncClient, sessions: async_sessionmaker[AsyncSession], project: str) -> None:
    """Record the history's runs, oldest version first, then move each one's creation to its start and its output to its end."""
    starts: dict[str, datetime] = {}
    count = 0
    for manifest, runs in HISTORY:
        for run in runs:
            count += 1
            run_id, start = await _seed_run(client, project, f"seed-history-{count}", manifest, run)
            starts[run_id] = start
    async with sessions() as session, session.begin():
        for run_id, start in starts.items():
            await session.execute(update(Run).where(Run.id == run_id).values(created_at=start))
            ended = select(Run.ended_at).where(Run.id == run_id).scalar_subquery()
            dated = {"created_at": ended, "updated_at": ended}  # `updated_at` is when its change set merged
            await session.execute(update(RunOutputRow).where(RunOutputRow.run_id == run_id).values(dated))
