"""
What a person's pages list, and what each role may do, on the route matrix's world (`docs/spec/access.md`, Auth).

A person lists only their own projects (`listed`): projects, search, the Inbox, Home and the stream show nothing of a
project they have no role on, a factory admin's included (who lists the factory's own, internal, projects too), though
a factory admin opens any project by link. Project outputs carry the viewer's `access` from `can`, per role. A
`viewer` reads a project's Inbox, but marks and answers nothing in it.
"""

import json
from collections.abc import AsyncIterator
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api.events import ChangeEvent, ChangeType
from fact.core.access_models import ProjectAccess, User
from fact.core.enums import AccessRole
from fact.core.github import app as github_app
from fact.core.models import Notification, Project
from fact.core.settings import Settings
from route_matrix_client import HOST, Outcome, Who, headers_of, send
from route_matrix_seed import GATE, INTERNAL, PRIVATE, PROJECTS, PUBLIC, Seeded, UnreachableGitHub, seeded_app
from sqlalchemy import select, update
from sse_stream import open_stream

LISTS = [
    "/api/v1/projects",
    "/api/v1/search?q=hush",
    "/api/v1/search?q=task",
    "/api/v1/notifications?resolved=all",
    "/api/v1/project-activity",
    "/api/v1/needs-you-counts",
    "/api/v1/problems-to-fix",
    "/api/v1/runs",
]


@pytest.fixture
async def seeded(settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Seeded]:
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: UnreachableGitHub())
    async with seeded_app(settings, tmp_path / "homes") as found:
        yield found


async def _lists(seeded: Seeded, who: Who) -> str:
    """Return every list the person's pages read, as one text."""
    bodies = []
    for path in LISTS:
        reply = await send(seeded, who, "GET", path)
        assert reply.outcome is Outcome.PASS, (path, reply.status)
        bodies.append(reply.body)
    return "\n".join(bodies)


@pytest.mark.parametrize("who", [Who.USER, Who.FACTORY_ADMIN])
async def test_no_role_lists_nothing_hidden_and_a_factory_admin_still_opens_it_by_link(
    seeded: Seeded, who: Who
) -> None:
    lists = await _lists(seeded, who)
    assert PRIVATE not in lists
    assert (INTERNAL in lists) is (who is Who.FACTORY_ADMIN)  # the factory's own, which a factory admin lists
    by_link = await send(seeded, who, "GET", f"/api/v1/projects/{PRIVATE}")
    assert by_link.outcome is (Outcome.PASS if who is Who.FACTORY_ADMIN else Outcome.NOT_FOUND)


async def test_a_role_lists_its_projects_and_never_the_internal_one(seeded: Seeded) -> None:
    listed = await send(seeded, Who.VIEWER, "GET", "/api/v1/projects")
    assert sorted(p["name"] for p in json.loads(listed.body)) == sorted([PRIVATE, PUBLIC])
    assert INTERNAL not in await _lists(seeded, Who.VIEWER)
    inbox = json.loads((await send(seeded, Who.VIEWER, "GET", "/api/v1/notifications?resolved=all")).body)
    assert inbox["count"] == len([PRIVATE, PUBLIC])


@pytest.mark.parametrize(
    ("who", "access"),
    [
        (Who.USER, "read"),
        (Who.VIEWER, "read"),
        (Who.MEMBER, "write"),
        (Who.ADMIN, "admin"),
        (Who.FACTORY_ADMIN, "admin"),
    ],
)
async def test_project_outputs_carry_the_access_of_the_viewer_s_role(seeded: Seeded, who: Who, access: str) -> None:
    reply = await send(seeded, who, "GET", f"/api/v1/projects/{PUBLIC}")
    assert json.loads(reply.body)["access"] == access


@pytest.mark.parametrize(
    ("who", "project", "status"),
    [
        (Who.USER, PRIVATE, 404),
        (Who.FACTORY_ADMIN, PRIVATE, 403),  # reads it by link, but it is not one of theirs
        (Who.VIEWER, INTERNAL, 404),  # a role on the internal project never counts
        (Who.USER, PUBLIC, 200),  # what an anonymous visitor may follow, a person may too
    ],
)
async def test_a_stream_topic_outside_listed_is_refused(seeded: Seeded, who: Who, project: str, status: int) -> None:
    reply = await send(seeded, who, "GET", f"/api/v1/stream?topic=project:{project}")
    assert reply.status == status


@pytest.mark.parametrize(
    ("who", "topics", "mark", "hears"),
    [
        (Who.USER, f"home&topic=project:{PUBLIC}", PUBLIC, {PUBLIC}),  # no role: the public project it follows only
        (Who.FACTORY_ADMIN, "home&topic=notifications", None, {INTERNAL}),  # the factory's own project and problems
        (Who.VIEWER, "home", PUBLIC, {PUBLIC, PRIVATE}),
    ],
)
async def test_home_s_stream_carries_only_the_person_s_own_projects(
    seeded: Seeded, who: Who, topics: str, mark: str | None, hears: set[str]
) -> None:
    headers = {**headers_of(seeded, who, b""), "host": HOST}
    heard = set()
    async with open_stream(seeded.app, f"/api/v1/stream?topic={topics}", headers) as stream:
        for name in PROJECTS:
            seeded.app.state.broker.publish(ChangeEvent(type=ChangeType.RUN, id=f"r-{name}", project=name))
        seeded.app.state.broker.publish(ChangeEvent(type=ChangeType.NOTIFICATION, id="mark", project=mark))
        while (hint := json.loads((await stream.next()).data))["id"] != "mark":
            heard.add(hint["project"])
    assert heard == hears


async def test_home_has_the_problems_of_the_projects_a_person_may_write_and_not_of_those_they_view(
    seeded: Seeded,
) -> None:
    async with seeded.app.state.sessions() as session, session.begin():
        ids = {name: key for key, name in await session.execute(select(Project.id, Project.name))}
        for name in (PUBLIC, PRIVATE):
            problem = {"notification_type": "no_runner", "severity": "error", "title": "No runner"}
            session.add(Notification(project_id=ids[name], dedupe_key=f"no_runner:{name}", **problem))
        member = select(User.id).where(User.supabase_id == "matrix-member").scalar_subquery()
        of_public = (ProjectAccess.user_id == member, ProjectAccess.project_id == ids[PUBLIC])
        await session.execute(update(ProjectAccess).where(*of_public).values(role=AccessRole.VIEWER))

    rows = await send(seeded, Who.MEMBER, "GET", "/api/v1/problems-to-fix")

    assert [row["project"] for row in json.loads(rows.body)] == [PRIVATE]


async def test_a_viewer_reads_a_project_s_inbox_but_answers_and_marks_nothing(seeded: Seeded) -> None:
    inbox = await send(seeded, Who.VIEWER, "GET", f"/api/v1/projects/{PRIVATE}/notifications")
    (item,) = json.loads(inbox.body)["items"]
    read = f"/api/v1/notifications/{item['id']}/read"
    assert (await send(seeded, Who.VIEWER, "POST", read)).status == HTTPStatus.FORBIDDEN
    answer = json.dumps({"decision": "approve", "note": ""}).encode()
    gate = await send(seeded, Who.VIEWER, "POST", f"/api/v1/runs/r-{PRIVATE}/gates/{GATE}", answer)
    assert gate.status == HTTPStatus.FORBIDDEN
    marked = await send(seeded, Who.MEMBER, "POST", read)
    assert (marked.status, json.loads(marked.body)["read_at"] is not None) == (HTTPStatus.OK, True)
