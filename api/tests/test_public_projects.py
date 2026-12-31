"""
Public projects: an anonymous visitor reads a public project's pages, and nothing else (`docs/spec/access.md`, Auth).

The marked reads answer a public project, and 404 for a private, internal or unknown one; no route but a GET or HEAD
may admit one (every route against every caller: `test_route_matrix`). Logs and transcripts read as stored, the runner
having scrubbed them, by an anonymous reader as by a member; `/stream` follows one public project, ends once it is private, and counts its anonymous connections.
"""

import json
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from http import HTTPStatus

import pytest
from chat_reads_env import ChatTemporal, shown_page
from fact.api.auth import USER, UnclassedRouteError, mount
from fact.api.auth.mounting import route_policies
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_project
from fact.api.events import ChangeEvent, ChangeType
from fact.core.artifacts import step_key
from fact.core.benchmarks import BenchmarkTask
from fact.core.comparisons import Comparison
from fact.core.enums import ProjectVisibility, StepStatus
from fact.core.exposures import RunExposure
from fact.core.models import Notification, Project, Run, RunOutputRow, Step
from fact.core.scorers import ScorerRow
from fact.core.task_mirror_models import MirroredTask
from fastapi import APIRouter, FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update
from sse_stream import SseStream, open_stream

LOG = "cloning\nexport GITHUB_TOKEN=[scrubbed]\ndone, no newline at the end é"  # as the runner stored it
NOT_PUBLIC = ["priv", "inner", "nope"]  # private, internal (public on paper: internal wins), unknown
PUBLIC_PATHS = {"/health", "/health/factory", "/api/v1/version", "/api/v1/temporal/jwks"}
NOTIFICATION_IDS = {"pub": 1, "priv": 2, "inner": 3}  # each project's one Inbox item, a gate its run waits at
COMPARISON_IDS = {"pub": 1, "priv": 2, "inner": 3}


@pytest.fixture
async def seeded(app: FastAPI) -> FastAPI:
    """
    Projects `pub`, `priv` and `inner` (internal), each with a run, its steps, an output, a task and an Inbox item.

    One of each run's steps is a gate, whose chat a visitor of a public project reads.

    Each task is also a benchmark task, each run is exposed to an experiment, and each project has a scorer, for the
    Improve tab's reads.
    """
    app.state.temporal = ChatTemporal()
    now = datetime.now(UTC)
    async with app.state.sessions() as session, session.begin():
        for name, visibility, internal in [
            ("pub", "public", False),
            ("priv", "private", False),
            ("inner", "public", True),
        ]:
            row = Project(name=name, home_repo=f"o/{name}", visibility=visibility, internal=internal)
            session.add(row)
            await session.flush()
            run_id = f"r-{name}"
            session.add(
                Run(
                    id=run_id,
                    workflow_id=f"wf-{name}",
                    project_id=row.id,
                    task_key=_task(name),
                    workflow_type="standard",
                )
            )
            session.add(
                Step(
                    run_id=run_id,
                    stage_id="implement",
                    executor="agent",
                    attempt=1,
                    status=StepStatus.FINISHED,
                    started_at=now,
                    ended_at=now,
                )
            )
            gate = {"gate_id": "needs_human-1", "details": {"summary": "Ship it?"}}  # `_url` names it
            session.add(Step(run_id=run_id, stage_id="needs_human", executor="gate", attempt=1, outputs=gate))
            session.add(RunOutputRow(run_id=run_id, key="k", output_type="proposal"))  # `_url` names an output `k`
            session.add(MirroredTask(key=_task(name), project=name, title="t", state="open", body="b"))
            session.add(BenchmarkTask(project_id=row.id, task_key=_task(name)))  # the task is a benchmark task too
            scorer = {"name": "log", "task_key": f"fact:{name}/scorer-log", "version": "c"}  # `_url` names it
            session.add(ScorerRow(project_id=row.id, **scorer))
            compared = {"experiment": "log", "variants": ["on"], "pools": ["p"], "runs_each": 1, "config_version": "c"}
            compared |= {"id": COMPARISON_IDS[name], "project_id": row.id, "fact_version": "f"}
            session.add(Comparison(**compared))
            await session.flush()  # the run, before the notification and the exposure about it
            session.add(RunExposure(run_id=run_id, experiment="log", variant="default"))  # `_url` names it
            session.add(
                Notification(
                    id=NOTIFICATION_IDS[name],
                    project_id=row.id,
                    run_id=run_id,
                    notification_type="gate_waiting",
                    title=f"{name} waits at needs_human-1",
                    dedupe_key=f"{run_id}:gate:needs_human-1",
                )
            )
            session.add(shown_page(app, run_id, row.id, _task(name)))  # `_url` names its key and its file
            for file in ["output.log", "events.jsonl", "transcript.jsonl"]:
                app.state.artifacts.put_bytes(step_key(run_id, "implement", 1, file), LOG.encode())
    return app


def _task(name: str) -> str:
    return f"gh:o/{name}#1"


@pytest.fixture
async def anonymous(seeded: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=seeded, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


def _routes(app: FastAPI) -> list[tuple[str, str, bool]]:
    """Every route but the public ones as (method, path, whether its policy admits an anonymous visitor)."""
    return [
        (method, ctx.path, any(p.admits_anonymous for p in route_policies(ctx.dependant)))
        for included in app.routes
        for ctx in included.effective_route_contexts()
        for method in sorted(ctx.methods or ())
        if method != "OPTIONS" and ctx.path not in PUBLIC_PATHS
    ]


def _url(path: str, name: str) -> str:
    """Fill the path with project `name`'s run, task, stage and attempt, and add the query some reads need."""
    values = {
        "project": name,
        "run_id": f"r-{name}",
        "key:path": step_key(f"r-{name}", "implement", 1, "output.log")
        if path.startswith("/api/v1/artifacts/")
        else _task(name).replace("#", "%23"),
        "key": "k",  # an output's or a message's key, which holds no slash
        "file_id": "a1",
        "workflow_type": "standard",
        "stage_id": "implement",
        "attempt": "1",
        "gate_id": "needs_human-1",
        "name": "log",
        "notification_id": str(NOTIFICATION_IDS.get(name, 0)),
        "comparison_id": str(COMPARISON_IDS.get(name, 0)),
    }
    query = "?score=quality&subject=experiment&name=log"  # a scorer's score, and what a results chat is about
    return re.sub(r"{([^}]+)}", lambda m: values.get(m.group(1), "x"), path) + query


def _reads(app: FastAPI) -> list[str]:
    """Return the marked reads, the stream aside (its project is a topic, below)."""
    return [path for method, path, marked in _routes(app) if marked and method == "GET" and path != "/api/v1/stream"]


async def test_the_marked_reads_answer_a_public_project_and_not_found_otherwise(
    seeded: FastAPI, anonymous: AsyncClient
) -> None:
    reads = _reads(seeded)
    assert len(reads) > 10, "the marked reads were not found"  # noqa: PLR2004
    for path in reads:
        response = await anonymous.get(_url(path, "pub"))
        assert response.status_code == HTTPStatus.OK, (path, response.text)
        assert response.headers["cache-control"] == "no-store", path
        for name in NOT_PUBLIC:
            assert (await anonymous.get(_url(path, name))).status_code == HTTPStatus.NOT_FOUND, (path, name)


def test_mount_refuses_a_read_policy_on_a_write_method() -> None:
    for marked in [False, True]:
        router = APIRouter()
        router.post("/projects/{project}/x", dependencies=[USER, project("read", by_project(), anonymous=marked)])(
            lambda: None
        )
        with pytest.raises(UnclassedRouteError, match="not GET or HEAD"):
            mount(FastAPI(openapi_url=None), router)
    with pytest.raises(TypeError):
        project("write", by_project(), anonymous=True)


async def _output(app: FastAPI, path: str, headers: dict[str, str] | None) -> str:
    text = ""
    async with open_stream(app, path, headers) as stream:
        assert stream.status == HTTPStatus.OK
        while (event := await stream.next()).event != "end":
            text += json.loads(event.data)["text"]
    return text


@pytest.mark.parametrize("name", ["log", "transcript", "raw_transcript"])
async def test_an_anonymous_output_read_is_the_stored_bytes_as_a_member_s(seeded: FastAPI, name: str) -> None:
    path = f"/api/v1/runs/r-pub/stages/implement/attempts/1/output/{name}/stream"
    assert await _output(seeded, path, {}) == await _output(seeded, path, None) == LOG
    start = LOG.index("TOKEN")  # inside a line: read from there, as stored
    assert await _output(seeded, f"{path}?offset={start}", {}) == LOG[start:]
    async with open_stream(seeded, path.replace("r-pub", "r-priv"), {}) as stream:
        assert stream.status == HTTPStatus.NOT_FOUND


async def test_an_anonymous_visitor_reads_a_public_run_s_files_and_writes_none(anonymous: AsyncClient) -> None:
    def url(run_id: str) -> str:
        return f"/api/v1/artifacts/{step_key(run_id, 'implement', 1, 'output.log')}"

    read = await anonymous.get(url("r-pub"))
    assert (read.status_code, read.text, read.headers["cache-control"]) == (HTTPStatus.OK, LOG, "no-store")
    hidden = [url(f"r-{name}") for name in NOT_PUBLIC]  # private, internal, unknown
    for path in [*hidden, "/api/v1/artifacts/chat-uploads/pub/a1"]:  # and a key of no run
        assert (await anonymous.get(path)).status_code == HTTPStatus.NOT_FOUND, path
    assert (await anonymous.put(url("r-pub"), content=b"x")).status_code == HTTPStatus.UNAUTHORIZED
    assert (await anonymous.get(url("r-pub"))).text == LOG


async def test_project_outputs_carry_the_viewer_s_access(anonymous: AsyncClient, client: AsyncClient) -> None:
    read = await anonymous.get("/api/v1/projects/pub")
    assert read.json()["access"] == "read"
    signed_in = await client.get("/api/v1/projects/pub")
    assert (signed_in.json()["access"], signed_in.headers["cache-control"]) == ("admin", "no-store")  # the factory
    private = await client.get("/api/v1/projects/priv")
    assert private.json()["access"] == "admin"
    assert "cache-control" not in private.headers


async def test_a_public_project_s_inbox_reads_as_a_member_s_and_a_private_one_is_not_found(
    anonymous: AsyncClient, client: AsyncClient
) -> None:
    inbox = await anonymous.get("/api/v1/projects/pub/notifications")
    as_member = await client.get("/api/v1/notifications", params={"project": "pub"})
    assert inbox.json() == as_member.json()
    assert [item["title"] for item in inbox.json()["items"]] == ["pub waits at needs_human-1"]
    rows = (await anonymous.get("/api/v1/projects/pub/inbox")).json()
    assert ([row["item"] for row in rows["rows"]], rows["total"]) == (inbox.json()["items"], 1)
    one = await anonymous.get(f"/api/v1/projects/pub/notifications/{NOTIFICATION_IDS['pub']}")
    assert one.json() == inbox.json()["items"][0]
    another = await anonymous.get(f"/api/v1/projects/pub/notifications/{NOTIFICATION_IDS['priv']}")
    assert another.status_code == HTTPStatus.NOT_FOUND  # another project's item, through the public one's path
    assert (await anonymous.get("/api/v1/projects/priv/notifications")).status_code == HTTPStatus.NOT_FOUND
    assert (await anonymous.get("/api/v1/projects/priv/inbox")).status_code == HTTPStatus.NOT_FOUND
    assert (await anonymous.get("/api/v1/inbox")).status_code == HTTPStatus.UNAUTHORIZED
    assert (await anonymous.get("/api/v1/notifications")).status_code == HTTPStatus.UNAUTHORIZED  # every project's


async def test_an_anonymous_visitor_neither_answers_nor_reads_an_inbox_item(anonymous: AsyncClient) -> None:
    item = NOTIFICATION_IDS["pub"]
    assert (await anonymous.post(f"/api/v1/notifications/{item}/read")).status_code == HTTPStatus.UNAUTHORIZED
    answer = {"decision": "approve", "note": ""}
    gate = await anonymous.post("/api/v1/runs/r-pub/gates/needs_human-1", json=answer)
    assert gate.status_code == HTTPStatus.UNAUTHORIZED


STREAM = "/api/v1/stream?topic=project:"


async def _hints_until_mark(app: FastAPI, stream: SseStream, project_name: str) -> list[str]:
    mark = ChangeEvent(type=ChangeType.PROJECT, id="mark", project=project_name)
    app.state.broker.publish(mark)
    seen = []
    while (data := json.loads((await stream.next()).data))["id"] != "mark":
        seen.append(data["project"])
    return seen


async def test_an_anonymous_stream_follows_one_public_project_until_it_is_private(seeded: FastAPI) -> None:
    for refused, status in [
        ("/api/v1/stream?topic=project:priv", HTTPStatus.NOT_FOUND),
        ("/api/v1/stream?topic=project:inner", HTTPStatus.NOT_FOUND),
        ("/api/v1/stream?topic=home", HTTPStatus.UNAUTHORIZED),
        ("/api/v1/stream?topic=project:pub&topic=project:priv", HTTPStatus.UNAUTHORIZED),
    ]:
        async with open_stream(seeded, refused, {}) as stream:
            assert stream.status == status, refused
    async with open_stream(seeded, f"{STREAM}pub", {}) as stream:
        assert stream.status == HTTPStatus.OK
        seeded.state.broker.publish(ChangeEvent(type=ChangeType.RUN, id="r-priv", project="priv", run="r-priv"))
        seeded.state.broker.publish(ChangeEvent(type=ChangeType.RUN, id="r-pub", project="pub", run="r-pub"))
        assert await _hints_until_mark(seeded, stream, "pub") == ["pub"]
        async with seeded.state.sessions() as session, session.begin():
            await session.execute(
                update(Project).where(Project.name == "pub").values(visibility=ProjectVisibility.PRIVATE)
            )
        seeded.state.broker.publish(ChangeEvent(type=ChangeType.PROJECT, id="pub", project="pub"))
        assert await stream.ended()
    assert seeded.state.anonymous_streams == 0


async def test_anonymous_streams_are_capped(seeded: FastAPI) -> None:
    limit = seeded.state.settings.api.anonymous_stream_limit
    seeded.state.anonymous_streams = limit - 1
    async with open_stream(seeded, f"{STREAM}pub", {}) as first:
        assert first.status == HTTPStatus.OK
        async with open_stream(seeded, f"{STREAM}pub", {}) as extra:
            assert extra.status == HTTPStatus.TOO_MANY_REQUESTS
        async with open_stream(seeded, f"{STREAM}pub") as signed_in:  # a person is never counted
            assert signed_in.status == HTTPStatus.OK
