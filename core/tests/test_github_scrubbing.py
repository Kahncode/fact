import json
from collections.abc import Callable

import httpx
import pytest
from fact.core.github import ScrubbedField, github_client, scrubbed_posts
from fact.core.github.scrubbing import LINE_MAX_CHARS
from fact.core.secrets import MARKER

pytestmark = pytest.mark.real_betterleaks

# Made-up samples, built from parts so no scanner mistakes this file for a leak
_BODY = "Zx9Qw3Er7Ty1Ui5Op2As6Df0Gh4Jk8Lm3Nb7Vc"
GITHUB = "ghp_" + _BODY[:36]
CLIENT_TOKEN = "installation-" + _BODY[::-1]  # the client's own token: a held secret, whatever its shape

type Seen = list[httpx.Request]


def _ok(seen: Seen) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"number": 1, "html_url": "https://gh.test/o/r/pull/1"})

    return handler


def _client(seen: Seen) -> httpx.AsyncClient:
    return github_client(CLIENT_TOKEN, api_url="https://gh.test", transport=httpx.MockTransport(_ok(seen)))


@pytest.mark.parametrize(
    ("method", "path", "body", "where"),
    [
        ("POST", "/repos/o/r/issues/3/comments", {"body": f"token {GITHUB}"}, "a comment on o/r#3"),
        ("PATCH", "/repos/o/r/pulls/7", {"body": f"see {GITHUB}"}, "the PR body on o/r#7"),
        (
            "POST",
            "/repos/o/r/pulls",
            {"title": f"use {GITHUB}", "head": "fact/x", "base": "main"},
            "the PR title on o/r",
        ),
        ("POST", "/repos/o/r/issues", {"title": "t", "body": f"GITHUB_TOKEN={GITHUB}"}, "the issue body on o/r"),
        ("POST", "/repos/o/r/pulls/7/comments/9/replies", {"body": f"`{GITHUB}`"}, "a review reply on o/r#7"),
    ],
)
async def test_a_write_is_sent_scrubbed_and_reported(method: str, path: str, body: dict, where: str) -> None:
    seen: Seen = []
    async with _client(seen) as client:
        with scrubbed_posts() as scrubbed:
            await client.request(method, path, json=body)

    sent = json.loads(seen[0].content)
    assert GITHUB not in seen[0].content.decode()
    assert MARKER in json.dumps(sent)
    assert {k: v for k, v in sent.items() if MARKER not in str(v)} == {
        k: v for k, v in body.items() if GITHUB not in str(v)
    }  # the other fields go as they were
    (field,) = scrubbed
    assert field.where == where
    assert field.matched  # by its betterleaks rule
    assert not field.held


async def test_the_client_token_is_a_held_secret_named_never_shown() -> None:
    seen: Seen = []
    async with _client(seen) as client:
        with scrubbed_posts() as outer, scrubbed_posts() as inner:
            await client.post("/repos/o/r/issues/3/comments", json={"body": f"I used {CLIENT_TOKEN} here"})

    assert seen[0].content.decode().count(MARKER) == 1
    assert CLIENT_TOKEN not in seen[0].content.decode()
    assert outer == inner  # every open collector hears of it
    (field,) = inner
    assert field.held
    assert field.matched == ["GitHub token"]
    assert CLIENT_TOKEN not in repr(field)


async def test_reads_are_sent_unchanged() -> None:
    seen: Seen = []
    query = {"query": "query($q: String!) { search(query: $q) { issueCount } }", "variables": {"q": GITHUB}}
    async with _client(seen) as client:
        with scrubbed_posts() as scrubbed:
            await client.get("/search/issues", params={"q": GITHUB})
            await client.post("/graphql", json=query)

    assert GITHUB in str(seen[0].url)
    assert json.loads(seen[1].content) == query  # a GraphQL query writes nothing
    assert scrubbed == []


async def test_a_graphql_mutation_has_its_variables_scrubbed() -> None:
    seen: Seen = []
    mutation = "mutation($body: String!) { addComment(input: {body: $body}) { clientMutationId } }"
    async with _client(seen) as client:
        await client.post("/graphql", json={"query": mutation, "variables": {"body": f"x {GITHUB}"}})

    assert json.loads(seen[0].content) == {"query": mutation, "variables": {"body": f"x {MARKER}"}}


async def test_the_lines_kept_are_the_scrubbed_ones_holding_neither_secret() -> None:
    other = "ghp_" + _BODY[::-1][:36]
    key_lines = [_BODY[::-1], _BODY]  # a held secret that spans lines: the client's token
    token = "\n".join(key_lines)
    text = f"written [scrubbed] by hand\ntwo: {GITHUB} and {other}\nuntouched\nkey <{token}> end"
    seen: Seen = []

    async with github_client(token, api_url="https://gh.test", transport=httpx.MockTransport(_ok(seen))) as client:
        with scrubbed_posts() as scrubbed:
            await client.post("/repos/o/r/issues/3/comments", json={"body": text})

    (field,) = scrubbed
    assert field.lines == (f"two: {MARKER} and {MARKER}", f"key <{MARKER}> end")


@pytest.mark.parametrize(("before", "after"), [(400, 400), (0, 400), (400, 0)])
async def test_a_long_line_is_cut_around_the_marker(before: int, after: int) -> None:
    row = f"|{'a ' * (before // 2)}| {GITHUB} |{' b' * (after // 2)}|"
    async with _client([]) as client:
        with scrubbed_posts() as scrubbed:
            await client.post("/repos/o/r/issues/3/comments", json={"body": row})

    ((line,),) = [f.lines for f in scrubbed]
    assert MARKER in line
    assert len(line) <= LINE_MAX_CHARS + 4  # the two `… ` marks
    assert (line.startswith("…"), line.endswith("…")) == (before > 0, after > 0)


async def test_a_marker_the_text_already_held_does_not_move_or_hide_the_line() -> None:
    again = f"token {MARKER}\ntoken {GITHUB}"  # scrubbed once, then posted with the raw line again
    row = f"é {MARKER} {'a ' * 200}| {GITHUB} |"
    async with _client([]) as client:
        with scrubbed_posts() as scrubbed:
            await client.post("/repos/o/r/issues/3/comments", json={"body": again})
            await client.post("/repos/o/r/issues/3/comments", json={"body": row})

    repeated, long = [f.lines for f in scrubbed]
    assert repeated == (f"token {MARKER}",)
    assert long[0].endswith(f"| {MARKER} |")


def test_where_names_what_was_posted() -> None:
    field = ScrubbedField("PATCH", "/repos/o/r/issues/comments/55", "body", ())
    assert field.where == "a comment on o/r"
