"""Files another process reads while they are written: each replaced whole, never seen half written."""

import contextlib
import uuid
from pathlib import Path


def write_whole(path: Path, data: str | bytes, *, private: bool = False) -> None:
    """
    Replace `path` with `data` (its folder made when missing); on a failure the old file stays as it was.

    A `str` is written as `Path.write_text` does, in UTF-8 with the platform's line endings; `bytes` as they are, for a
    file whose line endings are the same everywhere. `private`: only its owner may read it, from before `data` is in it
    (POSIX; on Windows the folder's permissions apply).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    # unique, so two writers never share one; not ending as `path` does, so no reader's glob (`*.json`) finds it
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.touch(mode=0o600 if private else 0o666, exist_ok=False)
        if isinstance(data, str):
            temporary.write_text(data, encoding="utf-8")
        else:
            temporary.write_bytes(data)
        temporary.replace(path)
    except BaseException:
        with contextlib.suppress(OSError):  # the write's own error is the one to raise
            temporary.unlink(missing_ok=True)
        raise
