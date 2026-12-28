"""
Scrub what fact posts to GitHub (`docs/spec/secrets.md`, Secrets are scrubbed on write: Posts to GitHub).

`github_client` scrubs every string in the JSON body of a write (POST, PATCH, PUT) before the request is built, with
`fact.core.secrets` (betterleaks and the exact values the process holds, plus the client's own token), all of a body's
strings in one scan; reads are sent as they are. A GraphQL request is a read unless its query is a mutation, and then
only its variables are scrubbed: the query is fact's own text. A comment cannot be scrubbed after it is posted, so this
is the one place every poster goes through.

What a write scrubbed is a `ScrubbedField` (where, what matched by name and the scrubbed lines: never the value), logged
(without the lines) and appended to each `scrubbed_posts()` collector open in the current context, which is how the activity in progress hears of it
(`fact.worker.reporting` for a reported step, or an activity's own collector).
"""

import asyncio
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

import httpx
from fact.core.held_secrets import process_held
from fact.core.logging import get_logger
from fact.core.secrets import MARKER, Finding, Scrubbed, scrub_texts

WRITE_METHODS = frozenset({"POST", "PATCH", "PUT"})
GRAPHQL_PATH = "/graphql"
TOKEN_NAME = "GitHub token"  # noqa: S105 - a name, no secret; the client's own token, a held secret whatever the process's settings say
LINE_MAX_CHARS = 160  # of a scrubbed line kept for a person, around its `[scrubbed]`

log = get_logger(__name__)

type _Path = tuple[str | int, ...]


@dataclass(frozen=True)
class ScrubbedField:
    """One string of a write's JSON body that held a secret: the request's `method` and `path`, the `field` in it."""

    method: str
    path: str  # such as /repos/owner/repo/issues/12/comments
    field: str  # such as `body`, `variables.body`, `labels[0]`
    findings: tuple[Finding, ...]
    lines: tuple[str, ...] = ()  # those of the text as sent with a finding (`scrubbed_lines`)

    @property
    def held(self) -> bool:
        """Whether a secret the process holds matched, not only a betterleaks rule."""
        return any(f.held for f in self.findings)

    @property
    def matched(self) -> list[str]:
        """What matched, by name: each held secret's name and each betterleaks rule, once, held secrets first."""
        held = [f.held for f in self.findings if f.held]
        rules = [f.rule for f in self.findings if f.rule and not f.held]
        return list(dict.fromkeys([*held, *rules]))

    @property
    def where(self) -> str:
        """Where the text was going, for a person: `the PR body on owner/repo#12`, `a comment on owner/repo#3`."""
        return describe(self.method, self.path, self.field)


def describe(method: str, path: str, field: str) -> str:
    """Name what a write to `path` posts in `field`, for a person (`ScrubbedField.where`)."""
    parts = [p for p in path.split("/") if p]
    if parts[:1] != ["repos"] or len(parts) < 4:  # noqa: PLR2004 - repos/<owner>/<repo>/<what>
        return "a GraphQL mutation" if path == GRAPHQL_PATH else f"{method} {path} ({field})"
    repo, rest = f"{parts[1]}/{parts[2]}", parts[3:]
    number = rest[1] if len(rest) > 1 and rest[1].isdigit() else None
    on = f"{repo}#{number}" if number and rest[0] in {"issues", "pulls"} else repo
    if rest[0] == "pulls" and "comments" in rest:
        what = "a review reply" if rest[-1] == "replies" else "a review comment"
    elif "comments" in rest:
        what = "a comment"
    elif rest[0] == "pulls" and len(rest) <= 2:  # noqa: PLR2004 - pulls, pulls/<number>
        what = f"the PR {field}"
    elif rest[0] == "issues" and len(rest) <= 2:  # noqa: PLR2004 - issues, issues/<number>
        what = f"the issue {field}"
    else:
        what = f"the {field} of {method} {'/'.join(rest)}"
    return f"{what} on {on}"


_collectors: ContextVar[tuple[list[ScrubbedField], ...]] = ContextVar("github_scrubbed_posts", default=())


@contextmanager
def scrubbed_posts() -> Generator[list[ScrubbedField]]:
    """Collect what the GitHub writes made in this context scrubbed, until the block ends (collectors nest)."""
    found: list[ScrubbedField] = []
    token = _collectors.set((*_collectors.get(), found))
    try:
        yield found
    finally:
        _collectors.reset(token)


def _label(path: _Path) -> str:
    out = ""
    for part in path:
        out += f"[{part}]" if isinstance(part, int) else (f".{part}" if out else part)
    return out


def _strings(value: Any, path: _Path = ()) -> Iterator[tuple[_Path, str]]:  # noqa: ANN401 - any JSON value
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(item, (*path, str(key)))
    elif isinstance(value, list | tuple):
        for i, item in enumerate(value):
            yield from _strings(item, (*path, i))


def _replaced(value: Any, texts: dict[_Path, str], path: _Path = ()) -> Any:  # noqa: ANN401 - any JSON value
    if isinstance(value, str):
        return texts.get(path, value)
    if isinstance(value, dict):
        return {key: _replaced(item, texts, (*path, str(key))) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_replaced(item, texts, (*path, i)) for i, item in enumerate(value)]
    return value


def _scope(path: str, body: Any) -> tuple[_Path, Any] | None:  # noqa: ANN401 - any JSON value
    """Return the part of `body` to scrub and where it sits, or None for a body that writes nothing (a GraphQL read)."""
    if path != GRAPHQL_PATH:
        return (), body
    if not isinstance(body, dict) or not str(body.get("query", "")).lstrip().startswith("mutation"):
        return None
    return ("variables",), body.get("variables")


def scrubbed_lines(result: Scrubbed) -> tuple[str, ...]:
    """
    Return the lines of the scrubbed text where a secret was replaced, each shortened around its first replacement.

    Found by `result.marks`, so a `MARKER` the text already held counts for nothing, and only scrubbed text is quoted.
    """
    lines, start, marks = [], 0, list(result.marks)
    for line in result.text.split("\n"):
        end = start + len(line)
        here = [mark - start for mark in marks if start <= mark <= end]
        if here:
            indent = len(line) - len(line.lstrip())
            lines.append(_around_marker(line.strip(), here[0] - indent))
        start = end + 1
    return tuple(lines)


def _around_marker(line: str, at: int) -> str:
    """Return `line`, a long one cut to `LINE_MAX_CHARS` around the `MARKER` at `at`, with `…` where it was cut."""
    if len(line) <= LINE_MAX_CHARS:
        return line
    start = max(0, at - (LINE_MAX_CHARS - len(MARKER)) // 2)
    start = min(start, len(line) - LINE_MAX_CHARS)
    end = start + LINE_MAX_CHARS
    return f"{'… ' if start else ''}{line[start:end]}{' …' if end < len(line) else ''}"


async def scrub_body(method: str, path: str, body: Any, token: str | None) -> Any:  # noqa: ANN401 - any JSON value
    """
    Return `body` with every secret in its strings replaced by `[scrubbed]`, recording what it found.

    `SecretsError` when it cannot be scanned: a body is never sent unscanned.
    """
    scope = _scope(path, body)
    if scope is None:
        return body
    prefix, part = scope
    found = list(_strings(part, prefix))
    if not found:
        return body
    held = process_held()
    if token:
        held[TOKEN_NAME] = token
    scrubbed = await asyncio.to_thread(scrub_texts, [text for _, text in found], held)
    texts: dict[_Path, str] = {}
    for (where, _), result in zip(found, scrubbed, strict=True):
        if not result.findings:
            continue
        texts[where] = result.text
        record = ScrubbedField(method, path, _label(where), result.findings, scrubbed_lines(result))
        log.warning("github_post_scrubbed", method=method, path=path, field=record.field, matched=record.matched)
        for collector in _collectors.get():
            collector.append(record)
    return _replaced(body, texts) if texts else body


class ScrubbingClient(httpx.AsyncClient):
    """An `httpx.AsyncClient` whose writes' JSON bodies are scrubbed (`scrub_body`) before each request is built."""

    def __init__(self, *args: Any, token: str | None = None, **kwargs: Any) -> None:  # noqa: ANN401
        super().__init__(*args, **kwargs)
        self._token = token

    async def request(
        self,
        method: str,
        url: httpx.URL | str,
        *,
        json: Any = None,  # noqa: ANN401 - any JSON value
        **kwargs: Any,  # noqa: ANN401 - httpx's own arguments
    ) -> httpx.Response:
        """Send the request, a write's JSON body scrubbed of every secret first."""
        if json is not None and method.upper() in WRITE_METHODS:
            path = httpx.URL(str(url)).path
            json = await scrub_body(method.upper(), path, json, self._token)
        return await super().request(method, url, json=json, **kwargs)
