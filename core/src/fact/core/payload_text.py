"""
Text that goes in a payload or a prompt: cut to fit, and untrusted text fenced in its block.

`limit_text` cuts silently, `cut_text` with a notice inside the text, and `untrusted_block` fences untrusted text.
Workflow authors import what they need from `fact.sdk`, never from here.
"""

import re


def limit_text(s: str, max_bytes: int) -> str:
    """Cut `s` to at most `max_bytes` of UTF-8, on a character boundary. Use for any text that goes in a payload."""
    if max_bytes <= 0:
        return ""
    encoded = s.encode("utf-8")
    if len(encoded) <= max_bytes:
        return s
    return encoded[:max_bytes].decode("utf-8", errors="ignore")


CUT_MARKER = "[fact cut this text"  # starts every notice `cut_text` adds, so a reader can tell a cut input


def cut_text(  # noqa: PLR0913 - the notice's parts, each a keyword
    s: str, max_bytes: int, *, tail: bool = False, whole: str = "", total: int | None = None, cut: str = ""
) -> str:
    """
    Cut `s` to at most `max_bytes` of UTF-8 (`tail`: keep its end), saying so in a notice inside the text.

    For text an agent is given: it is never cut silently, the agent reads the notice, and the agent step records a
    warning for each value carrying `CUT_MARKER`. `whole` says where the whole text is, when it is kept somewhere;
    `total` is the whole text's size in bytes when `s` is already only part of it (a command's last lines), and `cut`
    then says what of it was left out, when that is not simply its start or end (a CI log's lines away from the failure).
    """
    encoded = s.encode("utf-8")
    size = len(encoded) if total is None else total
    if size <= max_bytes:
        return s
    where = f"; the whole text is {whole}" if whole else ""

    def notice(kept: int) -> str:
        part = cut or f"its {'start' if tail else 'end'}"
        return f"{CUT_MARKER}: {part} is cut, {kept} of {size} bytes kept, the limit is {max_bytes}{where}]"

    budget = max(0, max_bytes - len(notice(max_bytes).encode("utf-8")) - 2)
    kept = (encoded[max(0, len(encoded) - budget) :] if tail else encoded[:budget]).decode("utf-8", errors="ignore")
    note = notice(len(kept.encode("utf-8")))
    return f"{note}\n\n{kept}" if tail else f"{kept}\n\n{note}"


# Untrusted text fact puts in a prompt (CI logs, check output) goes in one block, which the prompt calls data, never
# instructions (`docs/spec/14-dogfooding-and-safety.md`, Security strategy, layer 4).
UNTRUSTED_TAG = "untrusted-data"
UNTRUSTED_OPEN = f"<{UNTRUSTED_TAG}>"
UNTRUSTED_CLOSE = f"</{UNTRUSTED_TAG}>"
_DELIMITER = re.compile(rf"<(?=\s*/?\s*{UNTRUSTED_TAG})", re.IGNORECASE)  # anything that could open or close a block
_SOURCE_MAX_BYTES = 512


def _inert(text: str) -> str:
    """Escape every `<` that starts a block delimiter, in any case or spacing, so the text cannot end its block."""
    return _DELIMITER.sub("&lt;", text)


def untrusted_block(source: str, text: str, max_bytes: int | None = None, *, tail: bool = False) -> str:
    """
    Wrap untrusted `text` in the untrusted-data block, after a line saying where it came from (`source`).

    The text cannot end the block early: every delimiter in it, and in `source` (which may carry a CI job's name), is
    escaped. With `max_bytes`, the text is cut (`cut_text`, `tail`: keep its end) so the whole block fits; never cut
    the block itself afterwards, which would drop its closing delimiter.
    """
    origin = limit_text(" ".join(source.split()), _SOURCE_MAX_BYTES)
    head, foot = f"{UNTRUSTED_OPEN}\nsource: {_inert(origin)}\n\n", f"\n{UNTRUSTED_CLOSE}"
    body = _inert(text)
    if max_bytes is not None:
        body = cut_text(body, max(0, max_bytes - len(f"{head}{foot}".encode())), tail=tail)
    return f"{head}{body}{foot}"
