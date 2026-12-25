"""
A runner's artifacts go straight to storage (`docs/spec/secrets.md`, Credentials stay where they belong).

The API, on the S3 store, presigns; the runner, with its pool token alone, uploads the transcript and log to a local
S3 itself.

Project `fact` runs on its pool `docker` (`fact/docker`), in its `.fact/project.yaml`.
"""

import gzip
from collections.abc import AsyncIterator
from pathlib import Path

import boto3
import httpx
import pytest
from fact.api.auth import pool_tokens
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.settings import Settings
from fact.core.settings_sections import ArtifactStoreSettings, S3Settings
from fact.worker import presigned
from fact.worker.reporting import StepReporter
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

BASE = "http://test"
TRANSCRIPT = b'{"type": "system"}\n{"type": "result"}\n'


@pytest.fixture
def settings(settings: Settings, local_s3: S3Settings) -> Settings:
    """Give the API's settings: only it holds the storage credentials."""
    return settings.model_copy(update={"artifact_store": ArtifactStoreSettings(s3=local_s3)})


@pytest.fixture
async def runner(app: FastAPI) -> AsyncIterator[tuple[AsyncClient, list[httpx.Request]]]:
    """Give a runner's client (its pool token for the API, anything else to the network) and every request it sends."""
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, "fact/docker", "test")).token
    headers = {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": "machine-1"}
    sent: list[httpx.Request] = []

    async def record(request: httpx.Request) -> None:
        sent.append(request)

    mounts = {"all://test": ASGITransport(app=app)}
    hooks = {"request": [record]}
    async with AsyncClient(base_url=BASE, headers=headers, mounts=mounts, event_hooks=hooks) as http:
        yield http, sent


async def test_a_runner_uploads_its_transcript_to_s3_with_a_presigned_url_and_no_credential(
    client: AsyncClient,
    run_id: str,
    runner: tuple[AsyncClient, list[httpx.Request]],
    local_s3: S3Settings,
    tmp_path: Path,
) -> None:
    http, sent = runner
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_bytes(TRANSCRIPT)
    reporter = StepReporter(BASE, http, log_dir=tmp_path / "logs", live_interval=3600)
    async with reporter.step(run_id, "implement", StepExecutor.AGENT, 1) as s:
        s.log("working")
        ref = await s.attach_transcript(transcript)
        s.finish(StepOutcome.PASSED)
    assert ref == f"runs/{run_id}/implement/1/transcript.jsonl"

    s3 = boto3.client(
        "s3",
        endpoint_url=local_s3.endpoint_url,
        region_name=local_s3.region,
        aws_access_key_id=local_s3.access_key_id,
        aws_secret_access_key=local_s3.secret_access_key.get_secret_value(),
    )
    assert gzip.decompress(s3.get_object(Bucket=local_s3.bucket, Key=ref)["Body"].read()) == TRANSCRIPT
    to_storage = [r for r in sent if r.url.host != "test"]
    assert {r.method for r in to_storage} == {"PUT"}  # the live output's and the final uploads
    assert all("authorization" not in r.headers and "x-fact-machine-id" not in r.headers for r in to_storage)
    assert not any(r.method == "PUT" and r.url.host == "test" for r in sent)  # no bytes through the API

    assert await reporter.download_text(ref) == TRANSCRIPT.decode()  # a presigned GET, straight from storage
    assert (await client.get(f"/api/v1/artifacts/{ref}")).content == TRANSCRIPT  # the UI reads through the API
    log = (await client.get(f"/api/v1/artifacts/{s.result.log_ref}")).text if s.result and s.result.log_ref else None
    assert log == "working\n"


def _open_handles(path: Path) -> list[str]:
    """Return the descriptors this process holds open on `path`, where the OS lists them (Linux); [] elsewhere."""
    fds = Path("/proc/self/fd")
    if not fds.is_dir():
        return []
    links: list[Path] = []
    for fd in fds.iterdir():
        try:
            links.append(fd.readlink())
        except OSError:  # closed since the listing
            continue
    return [str(link) for link in links if link.is_relative_to(path)]


async def test_an_upload_stopped_mid_body_holds_no_handle_on_its_file(tmp_path: Path) -> None:
    """
    Regression: a retried checkpoint failed on Windows (WinError 32) resetting its log's scrubbed copy.

    The live upload, canceled at the first attempt's end mid-body, left its body's generator suspended with the file
    open until the garbage collector found it.
    """
    path = tmp_path / "output.log.scrubbed"
    size = presigned.UPLOAD_CHUNK * 2
    path.write_bytes(b"x" * size)
    async with httpx.AsyncClient() as http:
        request = presigned.storage_request(http, "PUT", "http://store/key", path, size)
    body = aiter(request.stream)
    assert len(await anext(body)) == presigned.UPLOAD_CHUNK  # the send stops here; nothing closes the generator

    assert _open_handles(path) == []
    path.unlink()  # Windows refuses to delete a file still open
