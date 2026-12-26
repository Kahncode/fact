"""
`notify`: create a notification for a person through the API.

Idempotent: the API keeps one notification per `dedupe_key`, so the control queue's retry policy may run it again.
"""

import httpx
from fact.core.activity_contract import NOTIFY
from fact.core.activity_inputs import NotifyInput
from fact.core.api_paths import api_path
from fact.core.logging import bind_run, get_logger
from fact.worker.factory_api import accepted
from temporalio import activity

log = get_logger(__name__)


class NotifyActivities:
    def __init__(self, api_base_url: str, http_client: httpx.AsyncClient) -> None:
        self._base = api_path(api_base_url)
        self._http = http_client

    @activity.defn(name=NOTIFY)
    async def notify(self, spec: NotifyInput) -> int:
        """Create the notification, or find the one with the same `dedupe_key`; return its id."""
        with bind_run(spec.run_id):
            response = await self._http.post(f"{self._base}/notifications", json=spec.model_dump(mode="json"))
            accepted(f"notification {spec.dedupe_key}", response)
            notification_id = int(response.json()["id"])
            log.info(
                "notified",
                notification_type=spec.notification_type,
                notification_id=notification_id,
                dedupe_key=spec.dedupe_key,
            )
            return notification_id
