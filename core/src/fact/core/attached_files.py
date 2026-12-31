"""
The files a person attaches to a chat's message (`docs/spec/chat-files.md`): their names, where they are, what the agent reads.

An upload waits under `chat-uploads/<file id>/` until its message is taken, then is a file of the message's run beside
those its agent shows (`runs/<run>/chat/<file id>/`), and the workspace holds it as `attached/<file id>/<name>`, beside
the clones. A message is given to the workflow with its files' records (`fact.core.chat_files.ChatFile`), never their bytes.
"""

import re
import unicodedata
from collections.abc import Sequence
from pathlib import PurePosixPath

from fact.core.artifacts import RESERVED_NAMES, validate_key
from fact.core.chat_access import CHAT_ACCESS_DIR
from fact.core.chat_files import (
    ANY_TYPE,
    CHAT_FILE_MAX_BYTES,
    CHAT_FILES_DIR,
    PICTURE_TYPES,
    TEXT_TYPE,
    AttachedFile,
    ChatFile,
    media_type,
)
from fact.core.types import WorkspaceHandle
from pydantic import BaseModel, ConfigDict, Field

ATTACHED_DIR = "attached"  # beside the clones in the workspace, outside every repository
# a chat's folders its agent opens outside its clone: a harness that holds it there is told of them
CHAT_FOLDERS = (CHAT_FILES_DIR, ATTACHED_DIR, CHAT_ACCESS_DIR)
ATTACHED_MAX_BYTES = CHAT_FILE_MAX_BYTES
ATTACHED_MAX_FILES = 10  # of one message

_NAME_BYTES = 150  # a path stays under Windows' 260 characters, and a name under every file system's 255 bytes
_REFUSED = re.compile(r'[<>:"|?*`\x00-\x1f\x7f-\x9f\u2028\u2029]')  # by Windows, or by the line that lists it
_MEDIA_TYPE = re.compile(r"[a-z0-9][a-z0-9!#$&^_.+-]{0,60}/[a-z0-9][a-z0-9!#$&^_.+-]{0,60}")


class PlaceAttachedInput(BaseModel):
    """The files a chat's messages have, to write into its workspace before its turn (`place_attached`)."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    handle: WorkspaceHandle
    files: list[AttachedFile]


class PlacedAttached(BaseModel):
    """What `place_attached` could not write: the ids of the files whose bytes could not be read."""

    missing: list[str] = Field(default_factory=list)


def safe_name(name: str) -> str:
    """Return a file's name as every system can hold it, in one folder: never a path, a device or a hidden file."""
    last = unicodedata.normalize("NFC", name).replace("\\", "/").rsplit("/", 1)[-1]
    last = _REFUSED.sub("_", last).strip().rstrip(". ")
    if not last:
        return "file"
    if last.startswith(".") or last.split(".", 1)[0].rstrip().upper() in RESERVED_NAMES:
        last = f"_{last}"
    suffix = PurePosixPath(last).suffix
    suffix = suffix if len(suffix.encode()) <= _NAME_BYTES // 5 else ""
    stem = last.removesuffix(suffix).encode()[: _NAME_BYTES - len(suffix.encode())].decode(errors="ignore")
    return f"{stem.rstrip('. ')}{suffix}"


def attached_type(name: str, declared: str, *, text: bool) -> str:
    """
    Return the media type of a person's file, `text` when its bytes are one (`TextCheck`).

    A picture's by its name, then `TEXT_TYPE` for any text, a page and an SVG included, else what its name or the
    browser (`declared`) says.
    """
    known = media_type(name)
    if known in PICTURE_TYPES:
        return known
    if text:
        return TEXT_TYPE
    if known is not None:
        return known
    media = declared.split(";", 1)[0].strip().lower()
    return media if _MEDIA_TYPE.fullmatch(media) and media != TEXT_TYPE else ANY_TYPE


def _key_name(name: str) -> str:
    """Return the name as a storage key holds it: Supabase Storage refuses a key with any other character."""
    return safe_name(re.sub(r"[^A-Za-z0-9_.-]", "_", safe_name(name)))


def upload_prefix(file: str) -> str:
    """Return the folder `chat-uploads/<file id>` of a file whose message is not sent yet."""
    return validate_key(f"chat-uploads/{file}")


def upload_key(file: str, name: str) -> str:
    """Return the key `chat-uploads/<file id>/<name>` of a file whose message is not sent yet."""
    return validate_key(f"{upload_prefix(file)}/{_key_name(name)}")


def attached_key(run_id: str, file: str, name: str) -> str:
    """Return the key `runs/<run>/chat/<file id>/<name>` of a file of a person's message."""
    return validate_key(f"runs/{run_id}/chat/{file}/{_key_name(name)}")


def attached_parts(file: ChatFile) -> tuple[str, str, str]:
    """Return the file's path in the workspace, from its root, part by part."""
    return ATTACHED_DIR, safe_name(file.id), safe_name(file.name)


def size_text(size: int) -> str:
    """Return a file's size as a person reads it, such as `3.4 MB`."""
    if size < 1000:  # noqa: PLR2004 - bytes in a kB
        return f"{size} B"
    if size < 999_950:  # noqa: PLR2004 - a kB rounded up to 1.0 MB
        return f"{size / 1000:.1f} kB"
    return f"{size / 1_000_000:.1f} MB"


def _lines(files: Sequence[ChatFile]) -> list[str]:
    return [f"- `{'/'.join(attached_parts(each))}` ({size_text(each.size or 0)})" for each in files]


def with_attached(text: str, files: Sequence[ChatFile]) -> str:
    """Return a person's message as the agent gets it: their words first, so a command runs, then their files' paths."""
    if not files:
        return text
    listed = "\n".join(["Files attached to this message, from the workspace's root:", "", *_lines(files)])
    return f"{text}\n\n{listed}" if text.strip() else listed


def gone_note(deleted: Sequence[ChatFile], unread: Sequence[ChatFile]) -> str | None:
    """Tell the agent which files of the chat's messages it cannot open: deleted, or not read from the store."""
    told = [
        ("These attached files were deleted, and you cannot open them any more:", deleted),
        ("These attached files could not be put in the workspace: say so, and ask for them again if needed:", unread),
    ]
    return "\n\n".join("\n".join([said, "", *_lines(files)]) for said, files in told if files) or None


def file_names(files: Sequence[ChatFile]) -> str:
    """Return the files' names on one line, for a message that has no words."""
    return ", ".join(each.name for each in files)
