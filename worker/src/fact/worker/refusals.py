"""
Take a project's refusals out of the inbox once one of its versions loads (`fact.worker.generation.notify_refused`).

A refused version (its `.fact/` failing the check, a sandbox that does not build, a home out of reach) sends one
`error` notification keyed `version_refused:<project>:...`. The worker is the only one that knows when the project's
next version loads and is made current, so it resolves them then, through the API's own route
(`POST /notifications/{id}/resolve`), best effort: a failure only leaves them in the inbox until the next load. They
are matched by key, not by the notification's project, so one an older worker sent without its project goes too.
"""

import httpx
from fact.core.enums import NotificationKind
from fact.core.logging import get_logger

log = get_logger(__name__)

PAGE = 500  # the API's largest page: the open errors of every project


async def resolve_refusals(http: httpx.AsyncClient, api_url: str, project: str) -> None:
    """Resolve every open refusal of `project`: a version of it now loads."""
    base = api_url.rstrip("/")
    prefix = f"version_refused:{project}:"
    try:
        response = await http.get(
            f"{base}/api/v1/notifications", params={"kind": NotificationKind.ERROR.value, "limit": PAGE}
        )
        response.raise_for_status()
        for item in response.json():
            if str(item.get("dedupe_key", "")).startswith(prefix):
                (await http.post(f"{base}/api/v1/notifications/{item['id']}/resolve")).raise_for_status()
    except httpx.HTTPError as exc:
        log.warning("refusals_not_resolved", project=project, error=str(exc))
