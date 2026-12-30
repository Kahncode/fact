"""
`write_handoff`: save a run's handoff note on its row (`runs.handoff_note`), through the API.

Idempotent: a run has one note, so the control queue's retry policy may write it again.
"""

import httpx
from fact.core.activity_contract import WRITE_HANDOFF
from fact.core.activity_inputs import HandoffInput
from fact.core.api_paths import api_path
from fact.core.logging import bind_run, get_logger
from fact.worker.factory_api import accepted
from fact.worker.handoff import render_handoff
from temporalio import activity

log = get_logger(__name__)


class HandoffActivities:
    def __init__(self, api_base_url: str, http_client: httpx.AsyncClient) -> None:
        self._base = api_path(api_base_url)
        self._http = http_client

    @activity.defn(name=WRITE_HANDOFF)
    async def write_handoff(self, spec: HandoffInput) -> None:
        with bind_run(spec.run_id):
            body = {"handoff_note": render_handoff(spec)}
            response = await self._http.patch(f"{self._base}/runs/{spec.run_id}", json=body)
            accepted("the handoff note", response)
            log.info("handoff_written", steps=len(spec.steps), prs=len(spec.prs))
