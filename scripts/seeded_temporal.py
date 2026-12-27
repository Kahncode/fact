"""
The seeded API's stand-in for Temporal (`scripts/seeded_api.py`): the seeded runs have no workflow to call.

It answers a gate as the run's workflow and worker would, ending its step, which resolves its notification, answers the
status query with an empty status, routes a task as the `route` hooks would, holds no Schedule, and accepts a start,
whose run stays queued (`seeded_planning` and `seeded_edit` act on it as their workflows would).
"""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from http import HTTPStatus

import httpx
import seeded_chats
import seeded_edit
import seeded_planning
from fact.api.app import create_app
from fact.core.gates import (
    ANSWER_GATE,
    SEND_MESSAGE,
    STATUS,
    GateAnswer,
    GateDecision,
    SessionAck,
    SessionAction,
    WorkflowStatus,
)
from fact.core.hooks import HOOK_WORKFLOW, ROUTE, HookInput, HookOutput
from fact.core.settings import Settings
from fact.core.types import RunInput
from fastapi import FastAPI, HTTPException
from seeded_demo import PROJECT, _client, _send, keep_not_internal


class _SeededHandle:
    """A run's workflow as the API sees it: answering its open gate ends the gate step as the worker would."""

    def __init__(self, app: FastAPI, workflow_id: str) -> None:
        self._app = app
        self._workflow_id = workflow_id

    async def execute_update(self, name: str, answer: GateAnswer | SessionAction, **_: object) -> SessionAck | None:
        if name == SEND_MESSAGE and isinstance(answer, SessionAction):
            async with _client(self._app) as client:
                if seeded_edit.owns(self._workflow_id):
                    await seeded_edit.act(client, self._workflow_id, answer)
                else:
                    await seeded_planning.act(client, self._workflow_id, answer)
            return SessionAck()
        if name != ANSWER_GATE or not isinstance(answer, GateAnswer):
            raise HTTPException(HTTPStatus.NOT_IMPLEMENTED, f"the seeded API has no {name}")
        async with _client(self._app) as client:
            runs = await _send(client, "GET", f"/api/v1/runs?workflow_id={self._workflow_id}", {})
            run_id = runs[0]["id"]
            steps = (await _send(client, "GET", f"/api/v1/runs/{run_id}", {}))["steps"]
            step = next((s for s in steps if (s["outputs"] or {}).get("gate_id") == answer.gate_id), None)
            if step is None or step["status"] != "waiting":
                raise HTTPException(HTTPStatus.CONFLICT, f"gate {answer.gate_id!r} is not open")
            outcome = "passed" if answer.decision == GateDecision.APPROVE else "needs_human"
            outputs = {**step["outputs"], "decision": answer.decision, "note": answer.note}
            update = {"status": "finished", "outcome": outcome, "outputs": outputs}
            await _send(client, "PATCH", f"/api/v1/steps/{step['id']}", update)
            await _send(client, "PATCH", f"/api/v1/runs/{run_id}", {"status": "running"})
            if answer.decision == GateDecision.APPROVE:
                await _move_on(client, run_id, step["stage_id"])
        return None

    async def cancel(self, **_: object) -> None:
        """Cancel the run's workflow (Abandon): a planning session ends `stopped`, as the `plan` workflow would."""
        async with _client(self._app) as client:
            await seeded_planning.cancel(client, self._workflow_id)
            await seeded_edit.cancel(client, self._workflow_id)

    async def result(self, **_: object) -> None:
        """Wait for the workflow to end (Discard after its cancel): `cancel` has already ended the seeded run."""

    async def query(self, name: str, **_: object) -> WorkflowStatus:
        """Answer the status query a running run's page polls: the seeded runs report nothing beyond their rows."""
        if name != STATUS:
            raise HTTPException(HTTPStatus.NOT_IMPLEMENTED, f"the seeded API has no {name}")
        session = (
            seeded_edit.status(self._workflow_id)
            or seeded_planning.status(self._workflow_id)
            or seeded_chats.status(self._workflow_id)
        )
        return WorkflowStatus(session=session)


async def _move_on(client: httpx.AsyncClient, run_id: str, stage: str) -> None:
    """Start the stage after `stage` in the run's manifest, as its workflow would once a gate is answered."""
    manifest = (await _send(client, "GET", f"/api/v1/runs/{run_id}", {}))["manifest"] or []
    ids = [each["id"] for each in manifest]
    if stage not in ids or ids.index(stage) + 1 >= len(ids):
        return
    following = manifest[ids.index(stage) + 1]
    now = datetime.now(UTC).isoformat()
    step = {"stage_id": following["id"], "executor": following["executor"], "started_at": now}
    await _send(client, "POST", f"/api/v1/runs/{run_id}/steps", step)


SEEDED_BUILD = "seeded+config"  # the build id the seeded projects' `route` answers with


class _SeededClient:
    def __init__(self, app: FastAPI) -> None:
        self._app = app

    def get_workflow_handle(self, workflow_id: str) -> _SeededHandle:
        return _SeededHandle(self._app, workflow_id)

    async def execute_workflow(self, workflow: str, arg: HookInput, **_: object) -> HookOutput:
        """Answer `fact.hook` as the `route` hooks would: every task runs `standard`."""
        if workflow != HOOK_WORKFLOW or arg.hook != ROUTE:
            raise HTTPException(HTTPStatus.NOT_IMPLEMENTED, f"the seeded API runs no {workflow}")
        return HookOutput(result=json.dumps("standard"), build_id=SEEDED_BUILD)

    async def start_workflow(self, workflow: str, arg: object, *, id: str, **_: object) -> None:  # noqa: A002
        """Accept a start (Run now), as Temporal would: its run stays `queued`, as no worker picks it up."""
        if isinstance(arg, RunInput):
            seeded_planning.record_start(lambda: _client(self._app), workflow, id, arg)
            seeded_edit.record_start(lambda: _client(self._app), workflow, id, arg, f"example/{PROJECT}")

    async def list_schedules(self) -> AsyncIterator[object]:
        """List no Schedule, as a project going live reads them: no seeded home has a `.fact/schedules/`."""

        async def none() -> AsyncIterator[object]:
            for schedule in ():
                yield schedule

        return none()


class SeededTemporal:
    """Stands in for `TemporalConnection` (`app.state.temporal`): the seeded runs have no workflow to call."""

    address = "seeded"

    def __init__(self, app: FastAPI) -> None:
        self._client = _SeededClient(app)

    async def client(self, namespace: str | None = None) -> _SeededClient:  # noqa: ARG002 - every namespace alike
        return self._client


def serving_app(settings: Settings) -> FastAPI:
    """Return the API with `SeededTemporal` in place of Temporal, its projects as seeded, once its lifespan has started."""
    app = create_app(settings)
    lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def seeded_lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with lifespan(app):
            app.state.temporal = SeededTemporal(app)
            await keep_not_internal(app.state.sessions)  # the start made every project internal
            yield

    app.router.lifespan_context = seeded_lifespan
    return app
