"""
Database text is scrubbed on write (`docs/spec/secrets.md`, Secrets are scrubbed on write: Database text).

Every text and JSON column of the models is in `SCRUBBED` (`fact.api.scrubbed_columns`) or, with its reason, in `EXEMPT`
(`fact.api.exempt_columns`), so a new column is a reviewed choice; what agents and people write reaches the database scrubbed, and a person's request
that holds a token still succeeds.
"""

from datetime import UTC, datetime
from http import HTTPStatus

import pytest
from fact.api import exempt_columns, scrubbed_columns, scrubbing
from fact.core.access_models import User
from fact.core.audit_models import AuditEntry
from fact.core.db import Base
from fact.core.models import Step
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import JSON, Column, Integer, MetaData, Table, Text, select
from test_audit import _person, _Temporal

TOKEN = "ghp_" + "Zx9Qw3Er7Ty1Ui5Op2As6Df0Gh4Jk8Lm3Nb7"  # a pasted token
SAID = f"use {TOKEN} to clone"
SCRUBBED = "use [scrubbed] to clone"
RUN = {"workflow_id": "wf-scrub", "project": "fact", "task_key": "task:scrub", "workflow_type": "standard"}
AT = datetime(2026, 12, 4, 12, tzinfo=UTC).isoformat()


def _columns() -> list[Column]:
    return [column for table in Base.metadata.tables.values() for column in table.columns]


def test_every_text_column_is_scrubbed_or_exempt_with_a_reason() -> None:
    assert scrubbing.unlisted(_columns()) == []
    named = {f"{c.table.name}.{c.name}" for c in _columns() if scrubbing.is_text(c)}
    assert (scrubbed_columns.SCRUBBED | set(exempt_columns.EXEMPT)) - named == set(), (
        "a listed column is gone: remove it"
    )
    assert all(exempt_columns.EXEMPT.values()), "an exempt column needs its reason"


def test_a_new_text_column_in_neither_list_is_caught() -> None:
    notes = Table("notes", MetaData(), Column("id", Integer), Column("body", Text), Column("meta", JSON))
    assert scrubbing.unlisted(notes.columns) == ["notes.body", "notes.meta"]


@pytest.mark.real_betterleaks
async def test_what_agents_and_people_write_is_stored_scrubbed(app: FastAPI, client: AsyncClient) -> None:
    run_id = (await client.post("/api/v1/run-records", json=RUN)).json()["id"]
    step = {"stage_id": "implement", "executor": "agent", "attempt": 1, "queued_at": AT, "started_at": AT}
    step_id = (await client.post(f"/api/v1/runs/{run_id}/steps", json=step)).json()["id"]
    outputs = {"summary": SAID, "answer": {"notes": [SAID]}}
    patched = await client.patch(f"/api/v1/steps/{step_id}", json={"status": "finished", "outputs": outputs})
    output = {"output_type": "proposal", "data": {"create": [{"ref": "a", "title": SAID}]}}
    recorded = await client.put(f"/api/v1/runs/{run_id}/outputs/proposal", json=output)
    message = {"author_type": "person", "author": "ada", "source": "session", "body": SAID, "at": AT}
    said = await client.put(f"/api/v1/runs/{run_id}/messages/m1", json=message)
    noted = await client.patch(f"/api/v1/runs/{run_id}", json={"handoff_note": SAID})
    assert all(r.status_code == HTTPStatus.OK for r in (patched, recorded, said, noted))

    app.state.temporal = _Temporal()
    headers = await _person(app, "ada", admin=False, role=True)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=headers) as person:
        note = {"decision": "reject", "note": SAID}
        answered = await person.post(f"/api/v1/runs/{run_id}/gates/review-1", json=note)
    assert answered.status_code == HTTPStatus.OK, answered.text  # stored scrubbed, never refused

    async with app.state.sessions() as session:
        stored = await session.get(Step, step_id)
        entry = await session.scalar(select(AuditEntry).where(AuditEntry.action == "gate.answer"))
        assert await session.scalar(select(User.id).where(User.supabase_id == "ada")) == entry.actor
    assert stored.outputs == {"summary": SCRUBBED, "answer": {"notes": [SCRUBBED]}}
    assert entry.detail["note"] == SCRUBBED
    detail = (await client.get(f"/api/v1/runs/{run_id}")).json()
    (read,) = detail["outputs"]
    assert detail["handoff_note"] == SCRUBBED
    assert read["data"] == {"create": [{"ref": "a", "title": SCRUBBED}]}
    (message_out,) = (await client.get(f"/api/v1/runs/{run_id}/conversation")).json()
    assert message_out["body"] == SCRUBBED


def test_the_strings_of_one_flush_are_scanned_together_and_kept_apart() -> None:
    value = "made-up-value-1234"
    held = {"database password": value}
    texts = [f"a {value} b", "no secret", ""]
    assert scrubbing.scrub_all(texts, held) == ["a [scrubbed] b", "no secret", ""]
