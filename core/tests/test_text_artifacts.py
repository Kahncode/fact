"""Text artifacts read the same whether stored plain or compressed, by offsets of the text, on both stores."""

import gzip
import io
from pathlib import Path

import pytest
from fact.core.artifacts import ArtifactStore, LocalArtifactStore
from fact.core.s3_artifacts import S3ArtifactStore
from fact.core.settings_sections import S3Settings
from fact.core.text_artifacts import (
    PIECE,
    ArtifactReplacedError,
    decompressed,
    stored_text,
    text_from,
    text_size,
    text_tail,
)

KEY = "runs/r1/implement/1/output.log"
# several pieces of text, and more than one once compressed
TEXT = "".join(f"{i * 7919 % 100_003} é line {i}\n" for i in range(40_000)).encode()
STORED = {"plain": TEXT, "compressed": gzip.compress(TEXT, mtime=0)}


@pytest.fixture(params=["local", "s3"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> ArtifactStore:
    if request.param == "local":
        return LocalArtifactStore(tmp_path)
    s3: S3Settings = request.getfixturevalue("local_s3")
    return S3ArtifactStore.from_settings(s3)


@pytest.mark.parametrize("stored", STORED)
def test_a_text_reads_the_same_plain_or_compressed_from_any_offset(store: ArtifactStore, stored: str) -> None:
    store.put_bytes(KEY, STORED[stored])

    def read(offset: int) -> tuple[int, bytes]:
        start, pieces = text_from(store, KEY, offset)
        return start, b"".join(pieces)

    assert read(0) == (0, TEXT)
    assert read(PIECE + 5) == (PIECE + 5, TEXT[PIECE + 5 :])
    assert read(len(TEXT)) == (len(TEXT), b"")
    assert read(len(TEXT) + 1) == (0, TEXT)  # it holds less: from its start
    assert text_size(store, KEY) == len(TEXT)
    assert text_tail(store, KEY, 1000) == (TEXT[-1000:], len(TEXT))
    assert text_tail(store, KEY, len(TEXT) + 1) == (TEXT, len(TEXT))
    with store.open(KEY) as body:
        assert decompressed(KEY, body).read() == TEXT


def test_a_missing_or_empty_text_has_no_tail(store: ArtifactStore) -> None:
    assert (text_size(store, KEY), text_tail(store, KEY, 10)) == (None, (b"", 0))
    store.put_bytes(KEY, b"")
    assert (text_size(store, KEY), text_tail(store, KEY, 10)) == (0, (b"", 0))


def test_a_binary_artifact_that_is_a_gzip_file_stays_one(store: ArtifactStore) -> None:
    key, data = "runs/r1/result/widget.bundle", STORED["compressed"]
    store.put_bytes(key, data)
    assert b"".join(text_from(store, key)[1]) == data
    assert text_size(store, key) == len(data)
    assert stored_text(key, data) == data
    assert decompressed(key, io.BytesIO(data)).read() == data


@pytest.mark.parametrize("offset", [0, 10])
def test_a_file_replaced_between_two_pieces_never_mixes_its_versions(store: ArtifactStore, offset: int) -> None:
    store.put_bytes(KEY, TEXT)
    _, pieces = text_from(store, KEY, offset)
    first = next(pieces)
    store.put_bytes(KEY, STORED["compressed"])

    with pytest.raises(ArtifactReplacedError):
        next(pieces)
    reached = offset + len(first)
    assert first + b"".join(text_from(store, KEY, reached)[1]) == TEXT[offset:]
