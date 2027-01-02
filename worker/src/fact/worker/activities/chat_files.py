"""
`store_chat_files`: the files a chat's reply places in the conversation, from its workspace to the artifact store.

The agent writes them in `chat-files/` of its workspace, beside the clones (`fact.core.chat_files`), a folder each
interactive turn finds there (`make_folders`). Between the agent step and the reply's record, the workflow has this
activity take the files the reply names: each is read where the workspace is, never through a link, checked (its size,
and the bytes of a picture or a page), scrubbed when it is a text with the secrets the runner holds, and uploaded under
the run. One that cannot be shown comes back with why. The ids and keys are the reply's, so a retry
writes the same objects again. A file the store or the scan did not take fails the attempt.
"""

import asyncio
import base64
import os
import stat
import tempfile
from pathlib import Path

from fact.core.activity_contract import STORE_CHAT_FILES
from fact.core.artifacts import InvalidArtifactKeyError, scrubbed
from fact.core.attached_files import CHAT_FOLDERS
from fact.core.chat_file_inputs import StoreChatFilesInput, StoredChatFiles
from fact.core.chat_files import (
    ANY_TYPE,
    CHAT_FILE_MAX_BYTES,
    CHAT_FILES_DIR,
    PICTURE_TYPES,
    TEXT_TYPE,
    ChatFile,
    TextCheck,
    chat_file_key,
    file_id,
    media_type,
)
from fact.core.logging import bind_run, get_logger
from fact.core.secrets import SecretsError
from fact.core.types import WorkspaceHandle
from fact.worker.harness_files import IO_TIMEOUT_S
from fact.worker.reporting import StepReporter
from fact.worker.runners import Runner, RunnerError
from fact.worker.runners.base import ExecExit, ExecLine
from fact.worker.step_protocol import local, root_path
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)

MISSING = "the file is missing"
OUTSIDE = f"not a file of {CHAT_FILES_DIR}/ itself"
TOO_LARGE = f"larger than {CHAT_FILE_MAX_BYTES // 1024 // 1024} MB"
NOT_PICTURE = "not the picture the name says"
NOT_TEXT = "not UTF-8 text"
BAD_NAME = "the file's name cannot be stored"

REFUSED = {3: MISSING, 4: OUTSIDE, 5: TOO_LARGE}  # the exit codes of `READ`
# `$0` the folder, `$1` the file's name, `$2` the most bytes; never through a link, base64 keeps the bytes exact
READ = (
    '[ -L "$0" ] && exit 4; f="$0/$1"; [ -L "$f" ] && exit 4; [ -d "$f" ] && exit 4; [ -f "$f" ] || exit 3;'
    ' [ "$(wc -c < "$f")" -le "$2" ] || exit 5; head -c "$2" "$f" | base64'
)


class _NotShownError(Exception):
    """A file the conversation does not show; the message says why, for the person and the agent."""


async def make_folders(runner: Runner, handle: WorkspaceHandle) -> None:
    """Make the workspace's folders of a chat's files, shown and attached; best effort: the turn goes on."""
    paths = [root_path(runner, handle, each) for each in CHAT_FOLDERS]
    try:
        if local(runner):
            for path in paths:
                await asyncio.to_thread(os.makedirs, path, exist_ok=True)
            return
        code, output = await _exec(runner, handle, ["mkdir", "-p", *paths])
    except (OSError, RunnerError) as exc:
        code, output = -1, str(exc)
    if code != 0:
        log.warning("chat_files_folders_failed", paths=paths, code=code, error=output[-500:])


async def _exec(runner: Runner, handle: WorkspaceHandle, argv: list[str]) -> tuple[int, str]:
    out: list[str] = []
    code = -1
    async for item in runner.exec(handle, argv, timeout=IO_TIMEOUT_S):
        if isinstance(item, ExecLine):
            out.append(item.text)
        elif isinstance(item, ExecExit):
            code = item.exit_code
    return code, "".join(out)


def _read_local(folder: Path, name: str) -> bytes:
    """Read a file of this machine's workspace, opened without following a link."""
    path = folder / name
    try:
        found = path.lstat()
        if not stat.S_ISREG(found.st_mode) or path.resolve(strict=True).parent != folder:
            raise _NotShownError(OUTSIDE)
        if found.st_size > CHAT_FILE_MAX_BYTES:
            raise _NotShownError(TOO_LARGE)
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(path, flags), "rb") as f:
            data = f.read(CHAT_FILE_MAX_BYTES + 1)
    except FileNotFoundError:
        raise _NotShownError(MISSING) from None
    if len(data) > CHAT_FILE_MAX_BYTES:  # it grew since
        raise _NotShownError(TOO_LARGE)
    return data


def _checked(data: bytes, named: str | None) -> str:
    """Return the file's media type, when its bytes are the picture or page its name says (`named`)."""
    if named in PICTURE_TYPES:
        signed = {
            "image/png": data.startswith(b"\x89PNG\r\n\x1a\n"),
            "image/jpeg": data.startswith(b"\xff\xd8\xff"),
            "image/gif": data.startswith((b"GIF87a", b"GIF89a")),
            "image/webp": data[:4] == b"RIFF" and data[8:12] == b"WEBP",
        }
        if not signed[named]:
            raise _NotShownError(NOT_PICTURE)
        return named
    check = TextCheck()
    check.feed(data)
    if check.is_text():
        return named or TEXT_TYPE
    if named is not None:  # a page in UTF-16, say: a secret in it would not be found
        raise _NotShownError(NOT_TEXT)
    return ANY_TYPE


class ChatFileActivities:
    """The files of a chat's replies, from its workspace to the artifact store."""

    def __init__(self, runner: Runner, reporter: StepReporter) -> None:
        self._runner = runner
        self._reporter = reporter

    @activity.defn(name=STORE_CHAT_FILES)
    async def store_chat_files(self, spec: StoreChatFilesInput) -> StoredChatFiles:
        """Store each file the reply names (module docstring), one at a time: each may be 20 MB."""
        with bind_run(spec.run_id):
            files = [await self._file(spec, name) for name in spec.names]
            refused = [each.name for each in files if each.problem is not None]
            log.info("chat_files_stored", files=len(files) - len(refused), refused=refused)
        return StoredChatFiles(files=files)

    async def _file(self, spec: StoreChatFilesInput, name: str) -> ChatFile:
        file = file_id(spec.reply_id, name)
        try:
            media, size = await self._store(spec, name, file)
        except _NotShownError as exc:
            return ChatFile(id=file, name=name, problem=str(exc))
        except (OSError, RunnerError, SecretsError) as exc:
            msg = f"storing {CHAT_FILES_DIR}/{name} failed: {exc}"
            raise ApplicationError(msg) from exc  # retried: the runner may be busy, the scan may pass
        return ChatFile(id=file, name=name, media_type=media, size=size)

    async def _store(self, spec: StoreChatFilesInput, name: str, file: str) -> tuple[str, int]:
        """Upload one file; return its media type and stored size, or raise `_NotShownError`."""
        if "/" in name or "\\" in name or name in {".", ".."}:
            raise _NotShownError(OUTSIDE)
        try:
            key = chat_file_key(spec.run_id, file, name)
        except InvalidArtifactKeyError:
            raise _NotShownError(BAD_NAME) from None
        data = await self._read(spec.handle, name)
        media = _checked(data, media_type(name))
        if media not in PICTURE_TYPES:  # any other file is left as it is, unless it reads as UTF-8
            data = await asyncio.to_thread(scrubbed, data, self._reporter.held())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "file"
            await asyncio.to_thread(path.write_bytes, data)
            if not await self._reporter.upload(key, path, scrubbed=True):  # a text is, nothing else can be
                msg = f"uploading {CHAT_FILES_DIR}/{name} failed"
                raise ApplicationError(msg)
        return media, len(data)

    async def _read(self, handle: WorkspaceHandle, name: str) -> bytes:
        folder = root_path(self._runner, handle, CHAT_FILES_DIR)
        if local(self._runner):
            return await asyncio.to_thread(_read_local, Path(folder), name)
        argv = [self._runner.fact_sh, "-c", READ, folder, name, str(CHAT_FILE_MAX_BYTES)]
        code, output = await _exec(self._runner, handle, argv)
        if code in REFUSED:
            raise _NotShownError(REFUSED[code])
        if code != 0:
            msg = f"cannot read it ({code}): {output[-500:]}"
            raise RunnerError(msg)
        return base64.b64decode(output)
