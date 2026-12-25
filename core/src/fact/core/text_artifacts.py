"""
Text artifacts, stored plain or compressed with gzip, read the same either way (`docs/as-built/artifacts-and-streams.md`).

A runner compresses the final upload of each text file (`compress_file`); a live upload and what goes through the API
stay plain. A text artifact (`is_text`, by its name) is compressed when its first bytes are gzip's, which no text starts
with; any other artifact is never decompressed, even a gzip file. Every offset and size here counts the text's bytes,
never the stored ones, so a reader of a live file goes on in its compressed final version from where it was.

A compressed file is fetched once per reading, kept compressed in memory, and decompressed piece by piece. All of it
blocks: call it from async code through `asyncio.to_thread`.
"""

import gzip
import io
import shutil
from collections.abc import Iterator
from functools import partial
from pathlib import Path, PurePosixPath
from typing import BinaryIO, Protocol, cast

from fact.core.artifacts import ArtifactPart, ArtifactStore

GZIP_MAGIC = b"\x1f\x8b"
PIECE = 64 * 1024
TEXT_SUFFIXES = frozenset({".log", ".jsonl", ".json", ".md", ".txt", ".patch"})
GZIP_LEVEL = 6  # gzip's own default: Python's, 9, takes several times longer for about 1% less


class ArtifactReplacedError(OSError):
    """The artifact was replaced or emptied while it was read: what was read so far is of its earlier content."""


def is_text(key: str) -> bool:
    """Whether the artifact is a text file, by its name: only those are ever compressed or decompressed."""
    return PurePosixPath(key).suffix.lower() in TEXT_SUFFIXES


def compress_file(source: Path, target: Path) -> None:
    """Write `source` compressed as `target`; the same bytes always give the same file (no name, no time)."""
    with (
        source.open("rb") as text,
        target.open("wb") as out,
        gzip.GzipFile(filename="", mode="wb", compresslevel=GZIP_LEVEL, fileobj=out, mtime=0) as packed,
    ):
        shutil.copyfileobj(text, packed, PIECE)


def stored_text(key: str, data: bytes) -> bytes:
    """Return the content of artifact `key` from its whole stored bytes: decompressed when it is a compressed text."""
    return gzip.decompress(data) if is_text(key) and data.startswith(GZIP_MAGIC) else data


class Readable(Protocol):
    """A stream of bytes: up to `size` of them at each call, none at its end."""

    def read(self, size: int = -1, /) -> bytes: ...


class _Rejoined:
    """A stream whose first bytes were read to look at them, given back before the rest."""

    def __init__(self, head: bytes, rest: Readable) -> None:
        self._head, self._rest = head, rest

    def read(self, size: int = -1, /) -> bytes:
        if self._head:
            data, self._head = (self._head, b"") if size < 0 else (self._head[:size], self._head[size:])
            return data + self._rest.read() if size < 0 else data
        return self._rest.read(size)


def decompressed(key: str, body: Readable) -> Readable:
    """Return a stream of the content of artifact `key` from its stored bytes `body`, which the caller closes."""
    if not is_text(key):
        return body
    head = body.read(len(GZIP_MAGIC))
    stored = _Rejoined(head, body)
    return gzip.GzipFile(fileobj=cast("BinaryIO", stored), mode="rb") if head == GZIP_MAGIC else stored


def text_from(store: ArtifactStore, key: str, offset: int = 0) -> tuple[int, Iterator[bytes]]:
    """
    Return the text from byte `offset` on, in pieces, with where it starts: 0, the whole text, when it is shorter.

    The artifact is one `ArtifactStore.stat` found not empty.
    A plain file is read by ranges, each piece when asked for. Raises `ArtifactReplacedError`, here or between two
    pieces, when the artifact changed meanwhile, so no piece ever mixes two versions.
    """
    head = _part(store, key, 0, len(GZIP_MAGIC) if offset else PIECE)  # an offset costs a look at the first bytes
    if (packed := _packed(store, key, head)) is not None:
        start = offset if packed.seek(offset) == offset else packed.seek(0)
        return start, iter(partial(packed.read, PIECE), b"")
    start = offset if offset <= head.size else 0
    return start, _plain(store, key, head, start)


def text_size(store: ArtifactStore, key: str) -> int | None:
    """Bytes of the artifact's text; None when it does not exist. A compressed one is read whole to count them."""
    stat = store.stat(key)
    if stat is None or not stat.size:
        return None if stat is None else 0
    head = _part(store, key, 0, len(GZIP_MAGIC))
    if (packed := _packed(store, key, head)) is None:
        return head.size
    return sum(len(piece) for piece in iter(partial(packed.read, PIECE), b""))


def text_tail(store: ArtifactStore, key: str, length: int) -> tuple[bytes, int]:
    """Return the last `length` bytes of the artifact's text and its whole size; nothing when it does not exist."""
    stat = store.stat(key)
    if stat is None or not stat.size:
        return b"", 0
    head = _part(store, key, 0, len(GZIP_MAGIC))
    if (packed := _packed(store, key, head)) is None:
        return b"".join(_plain(store, key, head, max(0, head.size - length))), head.size
    tail, size = b"", 0
    for piece in iter(partial(packed.read, PIECE), b""):
        tail, size = (tail + piece)[-length:], size + len(piece)
    return tail, size


def _part(store: ArtifactStore, key: str, offset: int, length: int, version: str | None = None) -> ArtifactPart:
    """Read bytes known to be there, of `version` when given; raises when they are not: the artifact was replaced."""
    part = store.read(key, offset, length)
    if not part.data or (version is not None and part.version != version):
        msg = f"Artifact {key!r} was replaced while it was read"
        raise ArtifactReplacedError(msg)
    return part


def _packed(store: ArtifactStore, key: str, head: ArtifactPart) -> gzip.GzipFile | None:
    """Return the artifact's text when `head`, its first bytes, says it is compressed; reads only what follows them."""
    if not is_text(key) or not head.data.startswith(GZIP_MAGIC):
        return None
    data = head.data
    while len(data) < head.size:
        data += _part(store, key, len(data), head.size - len(data), head.version).data
    return gzip.GzipFile(fileobj=io.BytesIO(data))


def _plain(store: ArtifactStore, key: str, head: ArtifactPart, offset: int) -> Iterator[bytes]:
    if piece := head.data[offset:]:
        yield piece
        offset += len(piece)
    while offset < head.size:  # never past the end: S3 answers that with an error, which its logs keep
        piece = _part(store, key, offset, min(PIECE, head.size - offset), head.version).data
        offset += len(piece)
        yield piece
