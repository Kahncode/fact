"""The S3 artifact store (Supabase Storage hosted), against a local S3: what the API and the output stream rely on."""

from collections.abc import AsyncIterator

import httpx
import pytest
from fact.core.s3_artifacts import S3ArtifactStore
from fact.core.settings_sections import S3Settings

KEY = "runs/r1/implement/1/output.log"


@pytest.fixture
def store(local_s3: S3Settings) -> S3ArtifactStore:
    return S3ArtifactStore.from_settings(local_s3)


async def test_a_streamed_put_reads_back_by_range_and_past_the_end_is_empty(store: S3ArtifactStore) -> None:
    async def chunks() -> AsyncIterator[bytes]:
        yield b"line1\n"
        yield b"line2\n"

    await store.put_stream(KEY, chunks())
    stat, part = store.stat(KEY), store.read(KEY, 6, 100)
    assert stat is not None
    assert (stat.size, part.data, part.size) == (12, b"line2\n", 12)
    assert store.read(KEY, 12, 100).data == b""
    with store.open(KEY) as body:
        assert body.read() == b"line1\nline2\n"
    store.put_bytes(KEY, b"")  # emptied, as a retried step's live output starts over
    assert (store.exists(KEY), store.read(KEY, 0, 10).data) == (True, b"")


def test_a_missing_artifact_has_no_size_nor_bytes_and_cannot_be_opened(store: S3ArtifactStore) -> None:
    assert (store.exists(KEY), store.stat(KEY), store.read(KEY, 0, 10).data) == (False, None, b"")
    with pytest.raises(FileNotFoundError):
        store.open(KEY)


def test_a_presigned_put_needs_no_credential(store: S3ArtifactStore) -> None:
    assert httpx.put(store.presign("PUT", KEY, 60), content=b"x").is_success
    assert httpx.get(store.presign("GET", KEY, 60)).content == b"x"


def test_a_copy_reads_back_and_a_missing_source_is_not_found(store: S3ArtifactStore) -> None:
    store.put_bytes(KEY, b"x")

    store.copy(KEY, "runs/r2/chat/a1/x.png")

    assert (store.read("runs/r2/chat/a1/x.png", 0, 9).data, store.exists(KEY)) == (b"x", True)
    with pytest.raises(FileNotFoundError):
        store.copy("runs/none", "runs/r2/chat/a2/x.png")


def test_deleting_a_runs_prefix_deletes_its_objects_only(store: S3ArtifactStore) -> None:
    store.put_bytes(KEY, b"x")
    store.put_bytes("runs/r10/implement/1/output.log", b"y")  # `runs/r1` is a prefix of its name, not its folder

    store.delete_prefix("runs/r1")
    store.delete_prefix("runs/r2")  # nothing there

    assert (store.exists(KEY), store.exists("runs/r10/implement/1/output.log")) == (False, True)


def test_deleting_a_prefix_leaves_the_keys_to_keep(store: S3ArtifactStore) -> None:
    store.put_bytes(KEY, b"x")
    store.put_bytes("runs/r1/handoff.md", b"note")

    store.delete_prefix("runs/r1", keep=["runs/r1/handoff.md"])

    assert (store.exists(KEY), store.exists("runs/r1/handoff.md")) == (False, True)


def test_an_object_s3_answers_it_could_not_delete_fails_the_delete(
    store: S3ArtifactStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.put_bytes(KEY, b"x")
    refused = {"Errors": [{"Key": KEY, "Code": "InternalError"}]}  # beside a 200, so boto raises nothing
    monkeypatch.setattr(store.client, "delete_objects", lambda **_: refused)

    with pytest.raises(OSError, match="InternalError"):
        store.delete_prefix("runs/r1")
