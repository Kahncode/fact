"""
The files a chat's messages show (`docs/spec/chat-files.md`): their record, their formats, and how a reply names them.

A chat's agent writes a file in `CHAT_FILES_DIR` of its workspace, beside the clones, and places it in its reply as a
markdown image, `![caption](chat-files/<name>)`. The `store_chat_files` activity stores each one a reply names under
the message's run (`chat_file_key`), and the message keeps a `ChatFile` for each, one that is not shown included.

A picture and a page are known by their name's suffix, a text by its bytes (`TextCheck`), and any other file is a download.
"""

import codecs
import re
from pathlib import PurePosixPath
from urllib.parse import unquote
from uuid import UUID, uuid5

from fact.core.artifacts import validate_key
from markdown_it import MarkdownIt
from pydantic import BaseModel, ConfigDict, Field

CHAT_FILES_DIR = "chat-files"  # beside the clones in the workspace, outside every repository
CHAT_FILE_MAX_BYTES = 20 * 1024 * 1024
PAGE_TYPE = "text/html"
SVG_TYPE = "image/svg+xml"
TEXT_TYPE = "text/plain"  # a UTF-8 text of any format: code, a config, data, a log
ANY_TYPE = "application/octet-stream"  # any other file: a download
MEDIA_TYPES = {  # by suffix
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": SVG_TYPE,
    ".html": PAGE_TYPE,
    ".htm": PAGE_TYPE,
}
PICTURE_TYPES = frozenset(MEDIA_TYPES.values()) - {PAGE_TYPE, SVG_TYPE}  # whose bytes are no text

# reads a reply as the conversation draws it (CommonMark with GitHub's tables), so both see the same images
_MARKDOWN = MarkdownIt("commonmark").enable("table")
_IMAGE = re.compile(
    r"!\[(?P<caption>(?:\\.|[^\[\]\\]|\[[^\[\]]*\])*)\]\(\s*"
    rf"(?:<{CHAT_FILES_DIR}/[^<>\n]+>|{CHAT_FILES_DIR}/(?:[^\s()<>]|\([^\s()]*\))+)"
    r"(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)"
)


class TextCheck:
    """Whether a file's bytes, given piece by piece, are a UTF-8 text; one with a NUL is not (UTF-16, a binary)."""

    def __init__(self) -> None:
        self._decoder = codecs.getincrementaldecoder("utf-8")()
        self._ok = True

    def feed(self, data: bytes) -> None:
        """Read the next bytes."""
        self._read(data)

    def is_text(self) -> bool:
        """Return whether all the bytes read are a text, once the last are given."""
        self._read(b"", final=True)
        return self._ok

    def _read(self, data: bytes, *, final: bool = False) -> None:
        if not self._ok:
            return
        try:
            self._decoder.decode(data, final)
        except UnicodeDecodeError:
            self._ok = False
        else:
            self._ok = b"\x00" not in data


class ChatFile(BaseModel):
    """One file a message shows; with `problem`, one it names that is not shown, and why."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(max_length=64, pattern=r"^[0-9a-f]+$")
    name: str  # as the reply names it after `chat-files/`, percent-decoded
    media_type: str | None = None  # None: not shown
    size: int | None = Field(default=None, ge=0)  # in bytes, as stored; None: not shown
    problem: str | None = None  # why it is not shown, in words a person reads


class AttachedFile(ChatFile):
    """A file a person attached to a chat's message (`fact.core.attached_files`), with the run it was said in: its bytes are that run's."""

    run_id: str
    deleted: bool = False  # its run's files were deleted: nothing is left to write


def named_files(reply: str) -> list[str]:
    """Return the names of the files a reply's markdown images place, each once, in order; code is not read."""
    inline = (each for block in _MARKDOWN.parse(reply) for each in block.children or [])
    sources = (unquote(str(each.attrs["src"])) for each in inline if each.type == "image")
    folder = f"{CHAT_FILES_DIR}/"
    names = (source.removeprefix(folder) for source in sources if source.startswith(folder))
    return list(dict.fromkeys(name for name in names if name))


def with_captions(reply: str) -> str:
    """Return a reply with its files' captions in their place, for one line of it shown as plain text."""
    return _IMAGE.sub(lambda found: found["caption"], reply)


def file_id(reply_id: UUID, name: str) -> str:
    """Return the id of the file `name` of the reply `reply_id`: the same at each try."""
    return uuid5(reply_id, name).hex


def media_type(name: str) -> str | None:
    """Return the media type of the picture or page a file's name says it is; None for any other file."""
    return MEDIA_TYPES.get(PurePosixPath(name).suffix.lower())


def chat_file_key(run_id: str, file: str, name: str) -> str:
    """Return the key `runs/<run>/chat/<file id>/<name>` of a chat's file; `InvalidArtifactKeyError` on a bad name."""
    return validate_key(f"runs/{run_id}/chat/{file}/{name}")


def not_shown_note(files: list[ChatFile]) -> str | None:
    """Tell the agent, with its next message, which files of its reply were not shown; None when all were."""
    lines = [f"- `{CHAT_FILES_DIR}/{each.name}`: {each.problem}" for each in files if each.problem is not None]
    if not lines:
        return None
    return "\n".join(["## Files of your last reply that were not shown", "", *lines])
