"""
The part of a failed CI job's log a fix session reads: where the job failed, not only how its log ended.

A job's log often goes on well past its failure (service containers stopped, post-job cleanup), so its end alone may
hold none of it. The excerpt keeps, by priority, within one byte budget:

1. pytest's `short test summary info` block: each `FAILED`/`ERROR` test id with its message, and the counts;
2. the output of the step that failed, up to its first `##[error]` line (GitHub Actions marks the failing step so),
   its end kept first;
3. pytest's `FAILURES` and `ERRORS` sections, the tracebacks before those lines, their end kept first;
4. any other line starting `FAILED ` or `ERROR `.

Lines between the kept ones are replaced by a line saying how many were left out, and `cut_text`'s notice heads the
excerpt with the bytes kept of the whole. A log with none of these marks gives its end, cut as any text.
"""

import re
from dataclasses import dataclass

from fact.core.payload_text import cut_text

ERROR_MARK = "##[error]"  # how an Actions log marks the line where a step failed
GROUP_MARK = "##[group]"  # and the start of each step (`##[group]Run <command>`)
SUMMARY = "short test summary info"
TRACEBACK_SECTIONS = frozenset({"FAILURES", "ERRORS"})
NOTICE_ROOM = 512  # bytes left for `cut_text`'s notice
GAP_ROOM = 48  # bytes of each line saying how many lines were left out
CUT = "the log away from where the job failed"
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_HEADING = re.compile(r"^=+ (.+?) =+$")  # a pytest section heading: `==== FAILURES ====`
_FAILED = re.compile(r"^(FAILED|ERROR) ")


@dataclass(frozen=True)
class _Span:
    """Lines `start` to `end` (excluded) of the log; `tail`: when they do not all fit, keep their end."""

    start: int
    end: int
    tail: bool


def excerpt(text: str, max_bytes: int) -> str:
    """Return the part of `text` (a job's log) that shows its failure, within `max_bytes` of UTF-8 (`cut_text`)."""
    size = len(text.encode("utf-8"))
    if size <= max_bytes:
        return text
    lines = text.splitlines()
    spans = _spans(lines)
    kept = _fit(lines, spans, max_bytes - NOTICE_ROOM - GAP_ROOM)  # one gap's room for the log's end
    if not kept:
        return cut_text(text, max_bytes, tail=True)
    return cut_text(_render(lines, kept), max_bytes, tail=True, total=size, cut=CUT)


def _spans(lines: list[str]) -> list[_Span]:
    """Return the spans of the log that show its failure, most telling first; none when it has no mark."""
    plain = [_ANSI.sub("", line).strip() for line in lines]
    headings = [(i, m.group(1)) for i, line in enumerate(plain) if (m := _HEADING.match(line))]
    spans: list[_Span] = []
    for n, (i, title) in enumerate(headings):
        following = headings[n + 1][0] if n + 1 < len(headings) else _section_end(plain, i)
        if title == SUMMARY:  # through the next heading, the counts
            spans.insert(0, _Span(i, min(following + 1, len(lines)), tail=False))
        elif title in TRACEBACK_SECTIONS:
            spans.append(_Span(i, following, tail=True))
    if (step := _failed_step(plain)) is not None:
        spans.insert(1 if spans and not spans[0].tail else 0, step)
    spans += [_Span(i, i + 1, tail=False) for i, line in enumerate(plain) if _FAILED.match(line)]
    return spans


def _section_end(plain: list[str], start: int) -> int:
    """Return where a pytest section with no heading after it ends: at the step's next Actions mark, else the end."""
    return next((i for i in range(start + 1, len(plain)) if plain[i].startswith("##[")), len(plain))


def _failed_step(plain: list[str]) -> _Span | None:
    """Return the failing step's lines, from its `##[group]` to its first `##[error]` line; None without one."""
    error = next((i for i, line in enumerate(plain) if line.startswith(ERROR_MARK)), None)
    if error is None:
        return None
    start = next((i for i in range(error, -1, -1) if plain[i].startswith(GROUP_MARK)), 0)
    return _Span(start, error + 1, tail=True)


def _fit(lines: list[str], spans: list[_Span], room: int) -> set[int]:
    """
    Return the indexes of the lines kept: each span in turn, from its end or its start, while they fit `room`.

    A line kept away from every kept one may open a gap (a line saying how many were left out): it costs that line too,
    so the room goes to the gaps the kept lines make, however many spans there are.
    """
    kept: set[int] = set()
    for span in spans:
        order = range(span.end - 1, span.start - 1, -1) if span.tail else range(span.start, span.end)
        for i in order:
            if i in kept:
                continue
            cost = len(lines[i].encode("utf-8")) + 1
            if i - 1 not in kept and i + 1 not in kept:
                cost += GAP_ROOM
            if cost > room:
                break  # a span stays one piece: the lines past one that does not fit are left out
            kept.add(i)
            room -= cost
    return kept


def _render(lines: list[str], kept: set[int]) -> str:
    """Join the kept lines in their order, a line saying how many were left out in each gap."""
    out: list[str] = []
    last = -1
    for i in sorted(kept):
        if i > last + 1:
            out.append(_gap(i - last - 1))
        out.append(lines[i])
        last = i
    if last < len(lines) - 1:
        out.append(_gap(len(lines) - 1 - last))
    return "\n".join(out)


def _gap(count: int) -> str:
    return f"[... {count} lines left out ...]"
