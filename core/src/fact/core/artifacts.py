"""
Artifact store: files (logs, transcripts, diffs) kept outside the DB and addressed by key.

A store scrubs every text artifact it is given before storing it (`put_bytes`, `put_stream`;
`docs/spec/secrets.md`, Secrets are scrubbed on write): a UTF-8 text goes through `fact.core.secrets` with the secrets
the process holds (`held`), anything else is stored as is. A failed scan raises `SecretsError` and stores nothing. The
one exception is what a runner wrote, which it scrubbed itself: its presigned upload to the local store
(`put_stream(..., scrub=False)`, as S3 stores it).
"""

import asyncio
import os
import secrets
import shutil
import tempfile
from collections.abc import AsyncIterable, Collection, Generator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import BinaryIO, Literal, NamedTuple, Protocol, runtime_checkable

from fact.core.presign import URLSigner
from fact.core.secrets import Held, scrub

PresignMethod = Literal["GET", "PUT"]
TMP_DIR = ".tmp"
STEP_LOGS = "step-logs"  # under a machine's `data_dir`: `step-logs/<run_id>/`, the step logs its runner kept
RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def scrubbed(data: bytes, held: Held) -> bytes:
    """Return `data` with every secret in it replaced when it is a UTF-8 text; anything else as is."""
    if not data:
        return data
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data  # not a text artifact
    return scrub(text, held).text.encode("utf-8", errors="surrogatepass")


class InvalidArtifactKeyError(ValueError):
    """The key is empty, absolute, or would leave the store root."""


class ArtifactStat(NamedTuple):
    """An artifact's stored bytes now: how many, and a version that differs once they were written again."""

    size: int
    version: str


class ArtifactPart(NamedTuple):
    """Stored bytes read from an artifact, and the version and whole size of what they were read from."""

    data: bytes
    version: str
    size: int


NO_PART = ArtifactPart(b"", "", 0)


@runtime_checkable
class ArtifactStore(Protocol):
    """
    Backend-neutral interface: the local folder (`LocalArtifactStore`) or Supabase Storage (`S3ArtifactStore`).

    Every write scrubs a text artifact first (`scrubbed`), but a runner's own upload (`put_stream` with `scrub`
    False). Every call but `put_stream` blocks: call it from async code through `asyncio.to_thread`. `presign` returns a URL
    that allows one method on one key for `expires_in` seconds with no other credential: what a runner uploads and
    downloads through (`docs/spec/secrets.md`, Credentials stay where they belong). The local store's is a path on the
    API.

    `open`, `stat` and `read` give the stored bytes: a text artifact may be compressed, so its text and the offsets in
    it are read through `fact.core.text_artifacts`. Versions compare only with those of the same method.
    """

    def put_bytes(self, key: str, data: bytes) -> None: ...

    async def put_stream(self, key: str, chunks: AsyncIterable[bytes], *, scrub: bool = True) -> None: ...

    def copy(self, source: str, key: str) -> None: ...

    def open(self, key: str) -> BinaryIO: ...

    def exists(self, key: str) -> bool: ...

    def stat(self, key: str) -> ArtifactStat | None: ...

    def read(self, key: str, offset: int, length: int) -> ArtifactPart: ...

    def presign(self, method: PresignMethod, key: str, expires_in: int) -> str: ...

    def delete_prefix(self, prefix: str, keep: Collection[str] = ()) -> None: ...


def step_key(run_id: str, stage_id: str, attempt: int, name: str) -> str:
    """Key `runs/<run>/<stage>/<attempt>/<name>` for a file produced by a step attempt."""
    key = "/".join(("runs", run_id, stage_id, str(attempt), name))
    validate_key(key)
    return key


def run_prefix(run_id: str) -> str:
    """Key prefix `runs/<run>`: the folder of every artifact of a run."""
    return validate_key(f"runs/{run_id}")


def handoff_key(run_id: str) -> str:
    """Key `runs/<run>/handoff.md` of the note a run leaves at its end for the next run of its task."""
    key = f"runs/{run_id}/handoff.md"
    validate_key(key)
    return key


def session_key(run_id: str, session_id: str) -> str:
    """Key `runs/<run>/sessions/<session>.jsonl` of an agent session's file, kept while its run waits torn down."""
    return validate_key(f"runs/{run_id}/sessions/{session_id}.jsonl")


def validate_key(key: str) -> str:
    """Return the key if it is a safe relative POSIX-style path, else raise `InvalidArtifactKeyError`."""
    if not key or "\x00" in key:
        msg = "Artifact key is empty or contains a NUL byte"
        raise InvalidArtifactKeyError(msg)
    # Check both flavours so a Windows-style key is refused on every OS.
    for flavour in (PurePosixPath(key), PureWindowsPath(key)):
        if flavour.is_absolute() or flavour.anchor or flavour.drive:
            msg = f"Artifact key must be relative: {key!r}"
            raise InvalidArtifactKeyError(msg)
    parts = key.replace("\\", "/").split("/")
    for part in parts:
        if not part or part.startswith("."):
            msg = f"Artifact key has an empty or dot-leading segment: {key!r}"
            raise InvalidArtifactKeyError(msg)
        if part.endswith((".", " ")) or part.split(".", 1)[0].upper() in RESERVED_NAMES:
            msg = f"Artifact key has a segment that is not portable to Windows: {key!r}"
            raise InvalidArtifactKeyError(msg)
    if ":" in key:
        msg = f"Artifact key must not contain ':': {key!r}"
        raise InvalidArtifactKeyError(msg)
    return key


def _version(found: os.stat_result) -> str:
    return f"{found.st_ino}-{found.st_mtime_ns}-{found.st_size}"


class LocalArtifactStore:
    """Stores artifacts as files under `root`, scrubbed of `held`; its presigned URLs are the API's, signed by `signer`."""

    def __init__(self, root: Path, signer: URLSigner | None = None, held: Held | None = None) -> None:
        self.root = root.resolve()
        self.signer = signer or URLSigner(secrets.token_hex(32))
        self.held: Held = held or {}

    def path_for(self, key: str) -> Path:
        """Filesystem path of a key; it is always inside the root."""
        validate_key(key)
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root):
            msg = f"Artifact key escapes the store root: {key!r}"
            raise InvalidArtifactKeyError(msg)
        return path

    @contextmanager
    def _atomic(self, key: str) -> Generator[tuple[BinaryIO, Path]]:
        """Yield a temp file under `<root>/.tmp`; on success it replaces the target, readers never see a partial file."""
        dest = self.path_for(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp_dir = self.root / TMP_DIR
        tmp_dir.mkdir(exist_ok=True)
        fd, name = tempfile.mkstemp(dir=tmp_dir)
        tmp = Path(name)
        try:
            with os.fdopen(fd, "wb") as f:
                yield f, dest
            tmp.replace(dest)
        finally:
            tmp.unlink(missing_ok=True)

    def put_bytes(self, key: str, data: bytes) -> None:
        data = scrubbed(data, self.held)
        with self._atomic(key) as (f, _):
            f.write(data)

    async def put_stream(self, key: str, chunks: AsyncIterable[bytes], *, scrub: bool = True) -> None:
        if scrub:
            data = bytearray()
            async for chunk in chunks:
                data += chunk
            await asyncio.to_thread(self.put_bytes, key, bytes(data))
            return
        with self._atomic(key) as (f, _):
            async for chunk in chunks:
                await asyncio.to_thread(f.write, chunk)

    def copy(self, source: str, key: str) -> None:
        """Store the bytes of `source` as `key` too, as they are; `FileNotFoundError` when there are none."""
        with self.open(source) as stored, self._atomic(key) as (f, _):
            shutil.copyfileobj(stored, f)

    def open(self, key: str) -> BinaryIO:
        return self.path_for(key).open("rb")

    def exists(self, key: str) -> bool:
        return self.path_for(key).is_file()

    def stat(self, key: str) -> ArtifactStat | None:
        """Size and version of the stored bytes; None when the artifact does not exist yet."""
        try:
            found = self.path_for(key).stat()
        except FileNotFoundError:
            return None
        return ArtifactStat(found.st_size, _version(found))

    def read(self, key: str, offset: int, length: int) -> ArtifactPart:
        """Up to `length` stored bytes from `offset`; empty past the end or when the artifact does not exist."""
        try:
            with self.path_for(key).open("rb") as f:
                found = os.fstat(f.fileno())
                f.seek(offset)
                return ArtifactPart(f.read(length), _version(found), found.st_size)
        except FileNotFoundError:
            return NO_PART

    def presign(self, method: PresignMethod, key: str, expires_in: int) -> str:
        """Return the API path (`/api/v1/presigned/<key>?...`) allowing `method` on `key`."""
        validate_key(key)
        return self.signer.url(method, key, expires_in)

    def delete_prefix(self, prefix: str, keep: Collection[str] = ()) -> None:
        """
        Delete every artifact under `prefix` (a folder such as `run_prefix(run_id)`) but the keys in `keep`.

        Nothing there is no error.
        """
        path, kept = self.path_for(prefix), {self.path_for(key) for key in keep}
        if kept and path.is_dir():
            for file in [found for found in path.rglob("*") if found.is_file() and found not in kept]:
                file.unlink()
        elif path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)
