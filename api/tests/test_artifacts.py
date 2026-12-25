import gzip
from collections.abc import AsyncIterator
from http import HTTPStatus

import pytest
from fact.core.models import Project, Run
from fact.core.s3_artifacts import S3ArtifactStore
from fact.core.settings_sections import S3Settings
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

CHUNKS = 5
CHUNK_SIZE = 100_000
KEY = "runs/r1/implement/1/output.log"


@pytest.fixture(autouse=True)
async def runs(app: FastAPI) -> None:
    """Record the runs these keys name: a download finds its project through the key's run."""
    async with app.state.sessions() as session, session.begin():
        project_id = await session.scalar(select(Project.id).where(Project.name == "fact"))
        session.add_all(
            Run(id=run_id, workflow_id=f"wf-{run_id}", project_id=project_id, task_key="k", workflow_type="s")
            for run_id in ("r1", "r")
        )


async def test_upload_download(client: AsyncClient) -> None:
    put = await client.put(f"/api/v1/artifacts/{KEY}", content=b"line1\nline2\n")
    assert put.status_code == HTTPStatus.NO_CONTENT
    got = await client.get(f"/api/v1/artifacts/{KEY}")
    assert got.status_code == HTTPStatus.OK
    assert got.content == b"line1\nline2\n"
    assert got.headers["content-type"].startswith("text/plain")


@pytest.mark.parametrize("store", ["local", "s3"])
async def test_a_compressed_text_downloads_as_its_text_and_a_binary_gzip_file_as_it_is(
    app: FastAPI, client: AsyncClient, local_s3: S3Settings, store: str
) -> None:
    if store == "s3":
        app.state.artifacts = S3ArtifactStore.from_settings(local_s3)
    text = b"line\n" * CHUNK_SIZE
    packed, bundle = gzip.compress(text), "runs/r1/result/widget.bundle"
    app.state.artifacts.put_bytes(KEY, packed)
    app.state.artifacts.put_bytes(bundle, packed)

    got = await client.get(f"/api/v1/artifacts/{KEY}")
    assert got.content == text
    assert got.headers["content-type"].startswith("text/plain")
    assert (await client.get(f"/api/v1/artifacts/{bundle}")).content == packed


async def test_html_is_download_not_rendered(client: AsyncClient) -> None:
    await client.put("/api/v1/artifacts/runs/r/s/1/x.html", content=b"<script>1</script>")
    got = await client.get("/api/v1/artifacts/runs/r/s/1/x.html")
    assert got.headers["content-type"] == "application/octet-stream"
    assert got.headers["content-disposition"].startswith("attachment")
    assert got.headers["x-content-type-options"] == "nosniff"


async def test_multi_chunk_upload(client: AsyncClient) -> None:
    async def body() -> AsyncIterator[bytes]:
        for _ in range(CHUNKS):
            yield b"x" * CHUNK_SIZE

    await client.put("/api/v1/artifacts/runs/r/s/1/big.log", content=body())
    assert len((await client.get("/api/v1/artifacts/runs/r/s/1/big.log")).content) == CHUNKS * CHUNK_SIZE


async def test_jsonl_is_text_and_other_is_not(client: AsyncClient) -> None:
    await client.put("/api/v1/artifacts/runs/r/s/1/transcript.jsonl", content=b"{}\n")
    await client.put("/api/v1/artifacts/runs/r/s/1/diff.patch", content=b"x")
    assert (
        (await client.get("/api/v1/artifacts/runs/r/s/1/transcript.jsonl"))
        .headers["content-type"]
        .startswith("text/plain")
    )
    assert (
        not (await client.get("/api/v1/artifacts/runs/r/s/1/diff.patch"))
        .headers["content-type"]
        .startswith("text/plain")
    )


async def test_missing_is_404(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/artifacts/runs/nope/x.log")).status_code == HTTPStatus.NOT_FOUND


@pytest.mark.parametrize(
    "key", ["%2e%2e/x", "a/%2e%2e/%2e%2e/x", "..%2Fx", "C:%5Cx", "C:/x", "%2Fetc/passwd", "a%5C..%5Cx"]
)
async def test_escape_refused(client: AsyncClient, key: str) -> None:
    assert (await client.put(f"/api/v1/artifacts/{key}", content=b"x")).status_code == HTTPStatus.BAD_REQUEST
    assert (await client.get(f"/api/v1/artifacts/{key}")).status_code == HTTPStatus.NOT_FOUND  # outside a run


LIVE = "runs/r/implement/1/transcript.jsonl"


async def _append(client: AsyncClient, offset: int, data: bytes, key: str = LIVE) -> int:
    response = await client.patch(f"/api/v1/artifacts/{key}", params={"offset": offset}, content=data)
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()["size"]


async def test_appended_chunks_make_the_uploaded_file(client: AsyncClient) -> None:
    body = b'{"type": "system"}\n{"type": "assistant"}\n{"type": "result"}\n'
    await _append(client, 0, body[:10])
    await _append(client, 10, body[10:25])
    await _append(client, 10, body[10:25])  # a retried chunk is accepted and ignored
    await _append(client, 20, body[20:40])  # a chunk partly written already adds only its new bytes
    assert await _append(client, 40, body[40:]) == len(body)
    await client.put("/api/v1/artifacts/runs/r/implement/2/transcript.jsonl", content=body)

    uploaded = await client.get("/api/v1/artifacts/runs/r/implement/2/transcript.jsonl")
    assert (await client.get(f"/api/v1/artifacts/{LIVE}")).content == uploaded.content == body
    assert (await client.head(f"/api/v1/artifacts/{LIVE}")).headers["content-length"] == str(len(body))
    # once the end-of-step upload replaced the file, a late chunk changes nothing
    assert await _append(client, 0, b"late") == len(body)


async def test_append_past_the_end_is_refused(client: AsyncClient) -> None:
    await _append(client, 0, b"abc")
    response = await client.patch(f"/api/v1/artifacts/{LIVE}", params={"offset": 5}, content=b"xyz")
    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()["size"] == len(b"abc")
    assert (await client.get(f"/api/v1/artifacts/{LIVE}")).content == b"abc"


async def test_append_is_only_for_a_steps_log_and_transcript(client: AsyncClient) -> None:
    response = await client.patch("/api/v1/artifacts/runs/r/s/1/diff.patch", params={"offset": 0}, content=b"x")
    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert (await client.head("/api/v1/artifacts/runs/r/s/1/diff.patch")).status_code == HTTPStatus.NOT_FOUND
