"""
The route matrix: every route allows exactly what its policy says to every caller (`docs/spec/access.md`, Auth).

Each route of `route_matrix_table.TABLE` is sent by every principal (people of each role and a factory admin
among them) about a public, a private and an internal
project and must answer what the table says; a route with no row, or a row with no route, fails, and so does a route
made looser than its row (a policy changed in place, `can` letting anyone in). One seeded API serves each group of a
method's routes to each half of the callers: an allowed write is sent `{}` and refused (422) when it takes a body, and none
that passes removes what a later request is decided on (a project, a run, a pool token in use).
"""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from fact.api.app import create_app
from fact.api.auth import chat_gate
from fact.api.auth import policy as policy_module
from fact.api.auth.mounting import route_policies
from fact.api.auth.policy import Policy
from fact.core.github import app as github_app
from fact.core.settings import Settings
from route_matrix import app_routes, mismatches
from route_matrix_client import TOKENS, Outcome, Who
from route_matrix_seed import INTERNAL, PRIVATE, PUBLIC, Seeded, UnreachableGitHub, seeded_app
from route_matrix_table import TABLE

# a route that revokes its caller's own pool token goes after every other of its method, which a runner still calls
REVOKES = {("DELETE", "/api/v1/runner/token")}
ANYONE = [Who.ANONYMOUS, Who.WEBHOOK]  # no credential: a delivery's signature is none outside its route


@pytest.fixture
async def seeded(settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Seeded]:
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: UnreachableGitHub())
    async with seeded_app(settings, tmp_path / "homes") as found:
        yield found


def test_every_route_has_a_row_and_every_row_a_route(settings: Settings) -> None:
    served = set(app_routes(create_app(settings)))
    assert sorted(served - TABLE.keys()) == [], "a route with no row in route_matrix_table.TABLE"
    assert sorted(TABLE.keys() - served) == [], "a row of route_matrix_table.TABLE with no route"


# The callers in two halves, each on a world of its own, so each stays well inside the test timeout: the API tokens,
# and everyone else. Each half keeps `Who`'s order, the refused ones first.
CALLERS = {
    "tokens": [who for who in Who if who in TOKENS],
    "others": [who for who in Who if who not in TOKENS],
}

# Each method's routes in groups of at most this many, each on a world of its own, so a test stays a few seconds even
# on a slow machine: one test of every POST route took 45 s alone on a runner's sandbox, against a 60 s limit.
GROUP_SIZE = 12


def _groups() -> dict[str, tuple[str, list[str]]]:
    """Each method's paths in order, a revoking route after the others, cut into groups: `<method>-<n>` to each."""
    groups: dict[str, tuple[str, list[str]]] = {}
    for method in sorted({method for method, _ in TABLE}):
        paths = sorted((p for of, p in TABLE if of == method), key=lambda path: ((method, path) in REVOKES, path))
        for start in range(0, len(paths), GROUP_SIZE):
            groups[f"{method}-{start // GROUP_SIZE + 1}"] = (method, paths[start : start + GROUP_SIZE])
    return groups


GROUPS = _groups()


@pytest.mark.parametrize("callers", CALLERS.values(), ids=CALLERS.keys())
@pytest.mark.parametrize("group", GROUPS.values(), ids=GROUPS.keys())
async def test_every_route_answers_each_caller_as_its_table_row_says(
    seeded: Seeded, group: tuple[str, list[str]], callers: list[Who]
) -> None:
    method, paths = group
    found = [cell for path in paths for cell in await mismatches(seeded, method, path, callers)]
    assert found == []


def _policy(seeded: Seeded, method: str, path: str) -> Policy:
    (found,) = [
        policy
        for route in seeded.app.routes
        for ctx in route.effective_route_contexts()
        if ctx.path == path and method in (ctx.methods or ())
        for policy in route_policies(ctx.dependant)
    ]
    return found


async def test_a_read_marked_anonymous_against_its_row_fails_the_matrix(seeded: Seeded) -> None:
    method, path = "GET", "/api/v1/projects/{project}/tracker"
    policy = _policy(seeded, method, path)  # a module-level router's: put back for the next tests
    object.__setattr__(policy, "anonymous", True)
    try:
        loose = await mismatches(seeded, method, path)
    finally:
        object.__setattr__(policy, "anonymous", False)
    assert {(cell.who, cell.project, cell.got) for cell in loose} >= {(Who.ANONYMOUS, PUBLIC, Outcome.PASS)}


async def test_access_letting_anyone_in_fails_the_matrix(seeded: Seeded, monkeypatch: pytest.MonkeyPatch) -> None:
    for asks in (policy_module, chat_gate):  # a chat's token is asked about its person's access first, by its gate
        monkeypatch.setattr(asks, "can", lambda *_args: True)
    loose = await mismatches(seeded, "GET", "/api/v1/runs/{run_id}")
    hidden = {(who, name) for who in [*ANYONE, Who.USER, Who.TOKEN_OPERATOR] for name in [PRIVATE, INTERNAL]}
    roled = [Who.VIEWER, Who.MEMBER, Who.ADMIN, Who.TOKEN_READ, Who.TOKEN_MEMBER, Who.TOKEN_CHAT]
    no_role_counts = {(who, INTERNAL) for who in roled}
    assert {(cell.who, cell.project) for cell in loose} == hidden | no_role_counts
