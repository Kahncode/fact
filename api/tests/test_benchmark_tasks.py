"""
Benchmark tasks and their points (`fact.api.benchmark_tasks`, `fact.api.benchmark_points`, `routers.benchmarks`).

Only a done task fact ran is copied. A copy of acme's #4 takes its text, labels (not fact's own) and base SHA (the
fork point of its first work run with a PR; GitHub's compare and branch reads are stubbed), then never reads #4 again. A point's runs report medians and spread of cost,
machine time and each score, and the runtime versions their agent steps saw.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http import HTTPStatus
from pathlib import Path

import httpx
import pytest
from acme_github import DEEP, LATER, NEXT, WAITING
from fact.api import benchmark_bases
from fact.api.mirror import store
from fact.api.sync.budget import Deadline
from fact.core.benchmarks import BenchmarkPoint, BenchmarkRun
from fact.core.enums import RunOutcome, RunStatus, RunTrigger
from fact.core.models import Project, Run, RunOutputRow, Step
from fact.core.project_config import RepositoryConfig
from fact.core.score_models import RunScore
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import FakeApp, MirrorGitHub
from pass_env import sync_pass
from scheduler_env import write_config
from sqlalchemy import select
from task_repo import PROJECT

ISSUE = f"gh:acme/app#{NEXT}"
HEAD, FORK, MAIN = "a" * 40, "f" * 40, "c" * 40
URL = f"/api/v1/projects/{PROJECT}/benchmarks"
START = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, acme_home)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture(autouse=True)
def compared(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """GitHub's reads of a branch head and a fork point, stubbed: `MAIN` and `FORK`; returns the heads compared."""
    compared: list[str] = []

    async def default_head(_app: object, _repo: RepositoryConfig) -> str:
        return MAIN

    async def merge_base(_app: object, _repo: RepositoryConfig, head: str) -> str:
        compared.append(head)
        return FORK

    monkeypatch.setattr(benchmark_bases, "default_head", default_head)
    monkeypatch.setattr(benchmark_bases, "merge_base", merge_base)
    return compared


async def _project_id(app: FastAPI) -> int:
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert project is not None
        return project.id


async def _close(app: FastAPI, acme_app: FakeApp, closed: dict[int, str]) -> None:
    """Mirror acme's issues, then close each of `closed` for its reason."""
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))
    async with app.state.sessions() as session:
        for number, reason in closed.items():
            row = await store.find(session, f"gh:acme/app#{number}")
            assert row is not None
            row.state, row.close_reason = "closed", reason
        await session.commit()


async def _run(
    app: FastAPI,
    number: int = NEXT,
    run_id: str = "first",
    *,
    head: str | None = HEAD,
    day: int = 0,
) -> None:
    """Record a run of the issue, `day` days on; it pushed `head` to its PR on acme/home, or opened none (a chat's too)."""
    project_id, at = await _project_id(app), START + timedelta(days=day)
    async with app.state.sessions() as session:
        key = f"gh:acme/app#{number}"
        run = Run(id=run_id, workflow_id=f"wf-{run_id}", project_id=project_id, task_key=key, workflow_type="standard")
        run.status, run.started_at, run.ended_at = RunStatus.FINISHED, at, at + timedelta(hours=1)
        run.trigger = RunTrigger.PLAN if run_id == "chat" else RunTrigger.MANUAL
        run.created_at = at
        session.add(run)
        await session.flush()
        if head is not None:
            prs = [{"repo": "acme/home", "number": 3, "url": "u", "head_sha": head}]
            session.add(RunOutputRow(run_id=run_id, key="change_set", output_type="change_set", data={"prs": prs}))
        await session.commit()


async def test_only_a_done_task_fact_ran_is_offered_found_and_added(
    app: FastAPI, client: AsyncClient, acme_app: FakeApp
) -> None:
    closed = {NEXT: "completed", DEEP: "not_planned", WAITING: "completed"}
    await _close(app, acme_app, closed)
    for number, run_id in ((NEXT, "first"), (LATER, "open"), (DEEP, "dropped")):
        await _run(app, number, run_id)
    await _run(app, WAITING, "chat", head=None)  # planned in a chat, done by a person

    refused = {
        LATER: "is still open",
        DEEP: "was dropped",
        WAITING: "was never run by fact",
    }
    for number, reason in refused.items():
        answer = await client.post(URL, json={"task_key": f"gh:acme/app#{number}"})
        assert answer.status_code == HTTPStatus.UNPROCESSABLE_CONTENT, answer.text
        assert f"#{number} {reason}" in answer.json()["detail"]

    tasks = f"/api/v1/projects/{PROJECT}/tasks"
    for number in (NEXT, LATER, DEEP, WAITING):
        read = await client.get(f"{tasks}/gh%3Aacme%2Fapp%23{number}")
        assert read.json()["can_benchmark"] is (number == NEXT), read.text
    assert (await client.get("/api/v1/runs/first")).json()["can_benchmark"] is True
    assert (await client.get("/api/v1/runs/open")).json()["can_benchmark"] is False

    search = {"q": "Issue", "project": PROJECT, "limit": 20}
    every = (await client.get("/api/v1/search", params=search)).json()["tasks"]
    past = (await client.get("/api/v1/search", params={**search, "benchmarkable": True})).json()["tasks"]
    assert {ISSUE, f"gh:acme/app#{LATER}"} <= {t["key"] for t in every}
    assert [t["key"] for t in past] == [ISSUE]


async def test_adding_a_benchmark_task_copies_the_task_and_never_reads_it_again(
    app: FastAPI, client: AsyncClient, acme_github: MirrorGitHub, acme_app: FakeApp, compared: list[str]
) -> None:
    await _close(app, acme_app, {NEXT: "completed"})
    await _run(app, run_id="chat", head=None, day=-2)
    await _run(app, run_id="failed", head=None, day=-1)
    early = await client.post(URL, json={"task_key": ISSUE})
    assert early.status_code == HTTPStatus.UNPROCESSABLE_CONTENT, early.text
    assert "has no run of fact that opened a PR" in early.json()["detail"]
    assert (await client.get("/api/v1/runs/failed")).json()["can_benchmark"] is False

    await _run(app)
    await _run(app, run_id="follow-up", head="b" * 40, day=1)
    added = await client.post(URL, json={"task_key": ISSUE})
    assert added.status_code == HTTPStatus.CREATED, added.text
    bench = added.json()
    key = bench["key"]
    assert key == f"fact:{PROJECT}/bench-1"
    assert (bench["title"], bench["copied_from"], bench["work_type"]) == (f"Issue {NEXT}", ISSUE, "feature")
    assert bench["body"].startswith("Do it.")
    assert bench["labels"] == ["type:feature"]  # fact's own labels are the task's state, never copied
    assert bench["base_sha"] == {"acme/home": FORK}  # of the first work run that opened a PR
    assert compared == [HEAD]

    acme_github.issues[NEXT].title, acme_github.issues[NEXT].body = "Renamed", "Another body"
    acme_github.issues[NEXT].labels = ["type:bug"]
    seen = acme_github.requests[:]
    read = (await client.get(f"{URL}/tasks/{key}")).json()
    listed = (await client.get(URL)).json()

    assert (read["title"], read["body"], read["labels"]) == (bench["title"], bench["body"], ["type:feature"])
    assert [b["key"] for b in listed] == [key]
    assert acme_github.requests == seen  # read from the copy alone: nothing of the original
    tasks = await client.get(f"/api/v1/projects/{PROJECT}/tasks", params={"scope": "all"})
    assert key not in [t["key"] for t in tasks.json()["tasks"]]  # never in the Tasks list


async def test_adding_a_benchmark_task_says_why_when_github_times_out(
    app: FastAPI, client: AsyncClient, acme_app: FakeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def timed_out(*_args: object) -> str:
        msg = ""
        raise httpx.ReadTimeout(msg)

    monkeypatch.setattr(benchmark_bases, "merge_base", timed_out)
    await _close(app, acme_app, {NEXT: "completed"})
    await _run(app)

    refused = await client.post(URL, json={"task_key": ISSUE})

    assert refused.status_code == HTTPStatus.BAD_GATEWAY, refused.text
    assert refused.json()["detail"] == "cannot read the task's base commits: ReadTimeout"


async def test_a_benchmark_task_written_by_hand_names_every_base_and_deletes_keeping_its_history(
    client: AsyncClient,
) -> None:
    body = {"title": "Add a flag", "body": "Add `--dry`.", "work_type": "chore", "labels": ["cli"]}
    refused = await client.post(URL, json=body)
    assert refused.status_code == HTTPStatus.UNPROCESSABLE_CONTENT  # no base for acme/home

    added = await client.post(URL, json={**body, "base_sha": {"acme/home": MAIN}})
    assert added.status_code == HTTPStatus.CREATED, added.text
    assert (added.json()["copied_from"], added.json()["base_sha"]) == (None, {"acme/home": MAIN})
    key = added.json()["key"]
    counts = URL.replace("/benchmarks", "/improve-counts")
    assert (await client.get(counts)).json()["benchmarks"] == 1

    assert (await client.delete(f"{URL}/tasks/{key}")).status_code == HTTPStatus.OK
    assert (await client.get(counts)).json()["benchmarks"] == 0
    assert (await client.get(f"{URL}/tasks/{key}")).status_code == HTTPStatus.NOT_FOUND
    assert (await client.get(URL)).json() == []
    again = await client.post(URL, json={**body, "base_sha": {"acme/home": MAIN}})
    assert again.json()["key"] == f"fact:{PROJECT}/bench-2"  # a number is never reused


async def _point_with_runs(app: FastAPI, key: str) -> None:
    """Record a point of `key` whose three ended runs cost 1, 2 and 6, scored 0.5, 0.9 and 0.7, on two Claude Code CLIs."""
    project_id = await _project_id(app)
    async with app.state.sessions() as session:
        point = BenchmarkPoint(project_id=project_id, task_key=key, config_version="c1", fact_version="0.22.4")
        session.add(point)
        await session.flush()
        for n, (cost, seconds, score, cli) in enumerate(
            ((1, 60, 0.5, "2.1.0"), (2, 90, 0.9, "2.1.0"), (6, 30, 0.7, "2.2.0"))
        ):
            run = Run(id=f"b{n}", workflow_id=f"wf-b{n}", project_id=project_id, task_key=key, workflow_type="standard")
            run.status, run.outcome = RunStatus.FINISHED, RunOutcome.SUCCEEDED if n else RunOutcome.FAILED
            run.trigger, run.dry, run.config_version, run.fact_version = RunTrigger.BENCHMARK, True, "c1", "0.22.4"
            run.started_at, run.ended_at = START, START + timedelta(minutes=10 * (n + 1))
            run.cost_usd, run.machine_seconds = Decimal(cost), float(seconds)
            session.add(run)
            await session.flush()
            session.add(BenchmarkRun(run_id=run.id, point_id=point.id, scorers=["judge"]))
            session.add(RunScore(run_id=run.id, name="flaws", value=n, scorer="judge", scorer_version="c1"))
            session.add(RunScore(run_id=run.id, name="judge", value=score, scorer="judge", scorer_version="c1"))
            session.add(
                Step(
                    run_id=run.id,
                    stage_id="implement",
                    executor="agent",
                    harness="claude-code",
                    harness_version=cli,
                    served_model="opus",
                )
            )
        await session.commit()


async def test_points_report_medians_of_cost_machine_time_and_each_score_and_the_runtime_versions_seen(
    app: FastAPI, client: AsyncClient
) -> None:
    added = await client.post(URL, json={"title": "T", "base_sha": {"acme/home": MAIN}})
    key = added.json()["key"]
    await _point_with_runs(app, key)

    points = (await client.get(f"{URL}/tasks/{key}/points")).json()

    assert len(points) == 1
    point = points[0]
    assert (point["config_version"], point["fact_version"]) == ("c1", "0.22.4")
    assert (point["runs"], point["succeeded"], point["full"]) == (3, 2, True)
    assert (point["cost_usd"]["median"], point["cost_usd"]["low"], point["cost_usd"]["high"]) == (2, 1, 6)
    assert point["machine_seconds"]["median"] == 60  # noqa: PLR2004 - of 30, 60 and 90
    assert point["scores"]["judge"]["median"] == 0.7  # noqa: PLR2004 - of 0.5, 0.7 and 0.9
    assert [(v["harness_version"], v["served_model"]) for v in point["runtime_versions"]] == [
        ("2.1.0", "opus"),
        ("2.2.0", "opus"),
    ]
    assert point["score_names"] == ["judge", "flaws"]  # the score named as its scorer is, then the others
    assert [(run["id"], run["outcome"]) for run in point["run_list"]] == [
        ("b0", "failed"),
        ("b1", "succeeded"),
        ("b2", "succeeded"),
    ]


async def test_the_list_and_a_timeline_read_a_tasks_newest_points_only(app: FastAPI, client: AsyncClient) -> None:
    keys = [
        (await client.post(URL, json={"title": f"T{n}", "base_sha": {"acme/home": MAIN}})).json()["key"]
        for n in range(2)
    ]
    project_id = await _project_id(app)
    async with app.state.sessions() as session:
        for n in range(15):
            at = START + timedelta(days=n)
            point = {"project_id": project_id, "fact_version": "1", "created_at": at}
            session.add(BenchmarkPoint(task_key=keys[0], config_version=f"c{n}", **point))
            forced = {"experiment": "always", "variant": "on"}
            session.add(BenchmarkPoint(task_key=keys[1], config_version=f"c{n}", **point, **(forced if n else {})))
        await session.commit()

    listed = {task["key"]: task["recent"] for task in (await client.get(URL)).json()}
    newest = (await client.get(f"{URL}/tasks/{keys[0]}/points", params={"limit": 2})).json()

    assert [p["config_version"] for p in listed[keys[0]]] == [f"c{n}" for n in range(3, 15)]  # each task's own 12
    assert [p["config_version"] for p in listed[keys[1]]] == ["c0"]  # never one of a comparison
    assert [p["config_version"] for p in newest] == ["c13", "c14"]
