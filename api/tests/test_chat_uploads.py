"""
The files a person attaches to a chat's message, through the API (`docs/spec/chat-files.md`, What a person attaches).

Uploaded before the message, sent once by the one who attached them, served as pictures, plain texts
or downloads, and deleted when nothing
sends them.
"""

from collections.abc import AsyncIterator, Iterator
from datetime import timedelta
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api.routers import chat_uploads
from fact.api.sync import chat_uploads as old_uploads
from fact.api.sync.daily import run_daily
from fact.core.artifacts import run_prefix
from fact.core.attached_files import ATTACHED_MAX_FILES, attached_key, upload_key
from fact.core.conversation_models import ChatUpload
from fact.core.gates import SessionAction
from fact.core.model_columns import utcnow
from fact.core.models import Project
from fact.core.s3_artifacts import S3ArtifactStore
from fact.core.settings import Settings, reset_settings
from fact.core.settings_sections import S3Settings
from fastapi import FastAPI
from httpx import AsyncClient, Response
from planning_env import FakeTemporal, add_output, new_task, planner_settings, planning_app
from push_env import signed_in
from run_start_env import finish
from sqlalchemy import func, select
from task_repo import PROJECT
from temporalio.service import RPCError, RPCStatusCode

FILES = f"/api/v1/projects/{PROJECT}/chat/files"
SESSIONS = f"/api/v1/projects/{PROJECT}/planning-sessions"
BYTES = b"\x89PNG bytes"


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    yield planner_settings(tmp_path, acme_home, monkeypatch)
    reset_settings()


@pytest.fixture
def temporal() -> FakeTemporal:
    return FakeTemporal()


@pytest.fixture
async def app(settings: Settings, temporal: FakeTemporal) -> AsyncIterator[FastAPI]:
    async with planning_app(settings, temporal) as application:
        yield application


async def _upload(
    client: AsyncClient, name: str = "shot.png", media: str = "image/png", content: bytes = BYTES, files: str = FILES
) -> str:
    answer = await client.post(files, params={"name": name}, content=content, headers={"content-type": media})
    assert answer.status_code == HTTPStatus.CREATED, answer.text
    return answer.json()["id"]


async def _uploads(app: FastAPI) -> int:
    async with app.state.sessions() as session:
        return await session.scalar(select(func.count()).select_from(ChatUpload)) or 0


def _refused(answer: Response, reason: str, status: HTTPStatus = HTTPStatus.UNPROCESSABLE_CONTENT) -> None:
    assert (answer.status_code, reason in answer.text) == (status, True), answer.text


async def test_a_file_over_the_limit_is_refused_as_it_is_read_and_leaves_nothing(
    app: FastAPI, client: AsyncClient, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    limit = 2 * 1024 * 1024
    monkeypatch.setattr(chat_uploads, "ATTACHED_MAX_BYTES", limit)

    async def streamed() -> AsyncIterator[bytes]:  # no length is declared
        for _ in range(3):
            yield b"x" * 1024 * 1024

    for content in (b"x" * (limit + 1), streamed()):
        answer = await client.post(FILES, params={"name": "video.mov"}, content=content)
        _refused(answer, "video.mov is larger than 2 MB", HTTPStatus.CONTENT_TOO_LARGE)
    assert await _uploads(app) == 0
    assert [path for path in settings.artifacts_dir.rglob("*") if path.is_file()] == []
    await _upload(client, content=b"x" * limit)


async def test_a_message_sends_only_files_its_sender_attached_in_its_project_once_and_at_most_ten(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    run_id = (await new_task(client))["run"]["run_id"]
    messages = f"/api/v1/runs/{run_id}/session/messages"
    async with app.state.sessions() as session, session.begin():
        session.add(Project(name="other", home_repo="acme/other"))
    async with await signed_in(app, "ada", {PROJECT: "member"}) as ada:
        hers = await _upload(ada)
        assert (await client.delete(f"{FILES}/{hers}")).status_code == HTTPStatus.NOT_FOUND
    elsewhere = await _upload(client, files="/api/v1/projects/other/chat/files")
    mine = await _upload(client)

    async def send(*ids: str) -> Response:
        return await client.post(messages, json={"text": "Look.", "files": ids})

    _refused(await send(mine, hers), "not one you attached")
    _refused(await send(mine, elsewhere), "not one you attached")
    eleven = [mine, *[await _upload(client) for _ in range(ATTACHED_MAX_FILES)]]
    _refused(await send(*eleven), "at most 10 files")
    assert temporal.updates == []
    assert (await send(mine)).status_code == HTTPStatus.OK  # no refusal took it
    _refused(await send(mine), "shot.png was already sent")
    assert (await client.delete(f"{FILES}/{mine}")).status_code == HTTPStatus.NOT_FOUND
    assert (await client.delete(f"{FILES}/{eleven[1]}")).status_code == HTTPStatus.NO_CONTENT
    _refused(await send(eleven[1]), "it was deleted")


async def test_files_alone_make_a_message_whose_bytes_are_its_runs_and_nothing_at_all_is_refused(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    run_id = (await new_task(client))["run"]["run_id"]
    messages = f"/api/v1/runs/{run_id}/session/messages"
    file = await _upload(client, "..\\shot \u00e9.png")

    sent = await client.post(messages, json={"files": [file]})

    assert sent.status_code == HTTPStatus.OK, sent.text
    action = temporal.updates[-1][1]
    assert isinstance(action, SessionAction)
    assert (action.text, [(f.id, f.name, f.size) for f in action.files]) == (
        "",
        [(file, "shot \u00e9.png", len(BYTES))],
    )
    store = app.state.artifacts
    assert store.exists(attached_key(run_id, file, "shot \u00e9.png"))
    assert not store.exists(upload_key(file, "shot \u00e9.png"))
    for url in (messages, SESSIONS):
        blank = await client.post(url, json={"text": " ", "message": " "})
        assert blank.status_code == HTTPStatus.UNPROCESSABLE_CONTENT


async def test_a_message_the_run_refuses_gives_its_files_back(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, monkeypatch: pytest.MonkeyPatch
) -> None:
    messages = f"/api/v1/runs/{(await new_task(client))['run']['run_id']}/session/messages"
    file = await _upload(client)

    async def ended(*_args: object, **_kwargs: object) -> None:
        msg = "workflow execution already completed"
        raise RPCError(msg, RPCStatusCode.NOT_FOUND, b"")

    with monkeypatch.context() as patched:
        patched.setattr(FakeTemporal.Handle, "execute_update", ended)
        assert (await client.post(messages, json={"files": [file]})).is_error
    assert app.state.artifacts.exists(upload_key(file, "shot.png"))
    assert (await client.post(messages, json={"files": [file]})).status_code == HTTPStatus.OK
    assert len(temporal.updates) == 1


async def test_a_new_chat_and_a_resumed_draft_start_with_their_files_under_the_new_run(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    first = await _upload(client)
    created = await client.post(SESSIONS, json={"message": "", "files": [first]})
    assert created.status_code == HTTPStatus.CREATED, created.text
    key, run_id = created.json()["key"], created.json()["run"]["run_id"]
    opening = temporal.started[-1][1].resume_message
    assert opening is not None
    assert [f.id for f in opening.files] == [first]
    assert app.state.artifacts.exists(attached_key(run_id, first, "shot.png"))

    said = {"author_type": "person", "author": "Ada", "source": "session", "body": "", "at": "2026-12-03T12:00:00Z"}
    recorded = {**said, "files": [f.model_dump() for f in opening.files]}
    assert (await client.put(f"/api/v1/runs/{run_id}/messages/m1", json=recorded)).status_code == HTTPStatus.OK
    await add_output(app, run_id, "session", {"run_id": run_id, "stage_id": "plan", "session_id": "s-1"})
    await finish(client, run_id, "stopped")
    second = await _upload(client, "notes.pdf", "application/pdf")
    url = f"/api/v1/projects/{PROJECT}/tasks/{key}/plan"
    resumed = await client.post(url, json={"message": "And this.", "files": [second]})

    assert resumed.status_code == HTTPStatus.CREATED, resumed.text
    spec = temporal.started[-1][1]
    assert spec.resume_message is not None
    assert [f.id for f in spec.resume_message.files] == [second]
    assert spec.resumed_session is not None
    assert [(f.id, f.run_id, f.deleted) for f in spec.resumed_session.files] == [(first, run_id, False)]


async def test_an_attached_picture_is_shown_a_text_is_plain_text_and_the_rest_downloads(
    client: AsyncClient, temporal: FakeTemporal
) -> None:
    run_id = (await new_task(client))["run"]["run_id"]
    html = "<script>alert('é')</script>".encode()
    plain, download = ("inline", "text/plain; charset=utf-8"), ("attachment", "application/octet-stream")
    named = {
        "page.html": ("text/html", html, plain),
        "flow.svg": ("image/svg+xml", html, plain),
        "count.py": ("", html, plain),
        "shot.png": ("image/png", BYTES, ("inline", "image/png")),
        "lie.html": ("image/png", BYTES, download),
        "lie.txt": ("text/plain", BYTES, download),
        "cut.txt": ("text/plain", "é".encode()[:1], download),
    }
    ids = {name: await _upload(client, name, media, content) for name, (media, content, _) in named.items()}
    sent = await client.post(f"/api/v1/runs/{run_id}/session/messages", json={"files": list(ids.values())})
    assert sent.status_code == HTTPStatus.OK, sent.text
    action = temporal.updates[-1][1]
    assert isinstance(action, SessionAction)
    files = [each.model_dump() for each in action.files]
    said = {"author_type": "person", "author": "Ada", "source": "session", "body": "", "at": "2026-12-03T12:00:00Z"}
    url = f"/api/v1/runs/{run_id}/messages/m1"
    assert (await client.put(url, json={**said, "files": files})).status_code == HTTPStatus.OK

    for name, each in ids.items():
        served = await client.get(f"{url}/files/{each}")
        _, content, expected = named[name]
        assert (served.status_code, served.content) == (HTTPStatus.OK, content)
        shown = served.headers["content-disposition"].split(";")[0], served.headers["content-type"]
        assert shown == expected
        assert served.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("bucket", [False, True])
async def test_an_upload_no_message_sent_goes_after_a_day_on_either_store(
    app: FastAPI, client: AsyncClient, request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, *, bucket: bool
) -> None:
    if bucket:
        settings: S3Settings = request.getfixturevalue("local_s3")
        app.state.artifacts = S3ArtifactStore.from_settings(settings)
    monkeypatch.setattr(old_uploads, "UPLOADS_PER_BATCH", 1)
    run_id = (await new_task(client))["run"]["run_id"]
    old, older, sent, new = [await _upload(client) for _ in range(4)]
    assert (
        await client.post(f"/api/v1/runs/{run_id}/session/messages", json={"files": [sent]})
    ).status_code == HTTPStatus.OK
    async with app.state.sessions() as session, session.begin():
        for each in (old, older, sent):
            (await session.get_one(ChatUpload, each)).created_at = utcnow() - timedelta(hours=25)

    await run_daily(app.state, utcnow())

    store = app.state.artifacts
    assert [store.exists(upload_key(each, "shot.png")) for each in (old, older, new)] == [False, False, True]
    assert await _uploads(app) == 1
    kept = attached_key(run_id, sent, "shot.png")
    assert store.exists(kept)
    store.delete_prefix(run_prefix(run_id))  # what deletes a run's files (`fact.api.sync.run_files`)
    assert not store.exists(kept)
