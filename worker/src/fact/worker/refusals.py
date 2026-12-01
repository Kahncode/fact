"""
Notify a project's refused versions (`notify_refused`), and take them out of the inbox once one of its versions loads.

A refused version (its `.fact/` failing the check, a sandbox that does not build, a home out of reach) sends one
`error` notification keyed `version_refused:<project>:...`. The worker is the only one that knows when the project's
next version loads and is made current, so it resolves them then, through the API's own route
(`POST /notifications/{id}/resolve`), best effort: a failure only leaves them in the inbox until the next load. They
are matched by key, not by the notification's project, so one an older worker sent without its project goes too.
"""

import hashlib

import httpx
from fact.core.enums import NotificationKind
from fact.core.logging import get_logger
from fact.worker.generation import Refused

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
        for item in response.json()["items"]:
            if str(item.get("dedupe_key", "")).startswith(prefix):
                (await http.post(f"{base}/api/v1/notifications/{item['id']}/resolve")).raise_for_status()
    except httpx.HTTPError as exc:
        log.warning("refusals_not_resolved", project=project, error=str(exc))


def _refusal_key(item: Refused) -> str:
    """Key a refusal by its version, not its message: a failed build's output differs at every attempt."""
    if item.home_sha is None:  # refused before its SHA was known (the home unreachable): the message is all there is
        return f"version_refused:{item.project}:{hashlib.sha256(item.error.encode()).hexdigest()[:16]}"
    return f"version_refused:{item.project}:{item.home_sha}:{item.sandbox or ''}"


async def notify_refused(
    http: httpx.AsyncClient, api_url: str, refused: list[Refused], *, runner: bool = False
) -> None:
    """
    Best effort: one `error` notification per refused version (and sandbox), so a restart does not repeat it.

    A runner sends it to `POST /runner/notifications`, which its pool token passes for a project of its pool.
    """
    path = "/api/v1/runner/notifications" if runner else "/api/v1/notifications"
    for item in refused:
        key = _refusal_key(item)
        body = {
            "project": item.project,
            "title": f"Project {item.project}: the worker refused its version"[:300],
            "body": item.error,
            "dedupe_key": key,
        }
        if not runner:
            body["kind"] = NotificationKind.ERROR.value
        try:
            response = await http.post(api_url.rstrip("/") + path, json=body)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            log.warning("refusal_not_notified", project=item.project, error=str(exc))
