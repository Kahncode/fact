"""
The files a chat's messages show, through the API (`docs/spec/chat-files.md`): who opens them, and how shut in they are.

Whoever reads the conversation opens its files; a page and an SVG are served with no origin and no network, a text as
plain text, and any other file as a download.
"""

from http import HTTPStatus

import pytest
from fact.core.chat_files import chat_file_key
from fact.core.models import Project
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update

PAGE = b"<!doctype html><h1>Runs</h1>"
FILES = [
    {"id": "a1", "name": "page.html", "media_type": "text/html", "size": len(PAGE)},
    {"id": "a2", "name": "shot \u00e9.png", "media_type": "image/png", "size": len(PAGE)},
    {"id": "a3", "name": "flow.svg", "media_type": "image/svg+xml", "size": len(PAGE)},
    {"id": "a4", "name": "gone.png", "problem": "the file is missing"},
    {"id": "a5", "name": "page.py", "media_type": "text/plain", "size": len(PAGE)},
    {"id": "a6", "name": "runs.zip", "media_type": "application/octet-stream", "size": len(PAGE)},
]


async def _said(app: FastAPI, client: AsyncClient) -> str:
    """Record a run and a reply showing `FILES`; return the address its files are under."""
    body = {"workflow_id": "wf-files", "task_key": "task:M9-01", "workflow_type": "plan", "project": "fact"}
    run_id = (await client.post("/api/v1/run-records", json=body)).json()["id"]
    for file in FILES:
        app.state.artifacts.put_bytes(chat_file_key(run_id, file["id"], file["name"]), PAGE)
    said = {
        "author_type": "agent",
        "author": "Plan",
        "source": "session",
        "body": "Look.",
        "at": "2026-12-03T12:00:00Z",
    }
    url = f"/api/v1/runs/{run_id}/messages/m1"
    recorded = await client.put(url, json={**said, "files": FILES})
    assert recorded.status_code == HTTPStatus.OK, recorded.text
    (message,) = (await client.get(f"/api/v1/runs/{run_id}/conversation")).json()
    assert (message["key"], message["files_deleted"]) == ("m1", False)
    assert [(f["id"], f["name"], f["problem"]) for f in message["files"]] == [
        (f["id"], f["name"], f.get("problem")) for f in FILES
    ]
    return f"{url}/files"


async def test_a_page_is_served_with_no_origin_and_no_network_and_a_picture_as_itself(
    app: FastAPI, client: AsyncClient
) -> None:
    files = await _said(app, client)

    for file, media in (("a1", "text/html; charset=utf-8"), ("a3", "image/svg+xml; charset=utf-8")):
        page = await client.get(f"{files}/{file}")
        assert (page.status_code, page.content, page.headers["content-type"]) == (HTTPStatus.OK, PAGE, media)
        policy = [each.strip() for each in page.headers["content-security-policy"].split(";")]
        assert "sandbox allow-scripts" in policy  # and nothing more: no `allow-same-origin`
        assert "default-src 'none'" in policy
        assert not any("http" in each or "'self'" in each for each in policy if not each.startswith("frame-ancestors"))
        assert page.headers["x-content-type-options"] == "nosniff"
    picture = await client.get(f"{files}/a2")
    assert picture.headers["content-type"] == "image/png"
    assert picture.headers["content-disposition"].startswith("inline")
    assert picture.headers["x-content-type-options"] == "nosniff"
    for file, media, disposition in (
        ("a5", "text/plain; charset=utf-8", "inline"),
        ("a6", "application/octet-stream", "attachment"),
    ):
        served = await client.get(f"{files}/{file}")
        assert (served.content, served.headers["content-type"]) == (PAGE, media)
        assert served.headers["content-disposition"].startswith(disposition)
        assert served.headers["x-content-type-options"] == "nosniff"
        assert served.headers["content-security-policy"] == page.headers["content-security-policy"]
    for unknown in ("a4", "nope"):  # one that is not shown, one its message does not have
        assert (await client.get(f"{files}/{unknown}")).status_code == HTTPStatus.NOT_FOUND


@pytest.mark.parametrize(("visibility", "status"), [("public", HTTPStatus.OK), ("private", HTTPStatus.NOT_FOUND)])
async def test_a_visitor_opens_the_files_of_a_public_project_alone(
    app: FastAPI, client: AsyncClient, visibility: str, status: HTTPStatus
) -> None:
    files = await _said(app, client)
    async with app.state.sessions() as session:
        await session.execute(
            update(Project).where(Project.name == "fact").values(visibility=visibility, internal=False)
        )
        await session.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as visitor:
        conversation = files.replace("/messages/m1/files", "/conversation")
        assert (await visitor.get(conversation)).status_code == status
        assert (await visitor.get(f"{files}/a1")).status_code == status
