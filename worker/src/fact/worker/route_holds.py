"""
Tell the API a project version is current, so it releases the routing holds an older version left.

`POST /api/v1/projects/{project}/route-holds/release`, `fact.api.routing_holds`. Best effort: a failure is logged,
and the holds wait for the next version made current or a person.
"""

from urllib.parse import quote

import httpx
from fact.core.logging import get_logger

log = get_logger(__name__)


async def release_route_holds(http: httpx.AsyncClient, api_url: str, project: str, build_id: str) -> None:
    """Release the project's routing holds another version than `build_id` (now current) answered."""
    url = f"{api_url.rstrip('/')}/api/v1/projects/{quote(project, safe='')}/route-holds/release"
    try:
        (await http.post(url, json={"build_id": build_id})).raise_for_status()
    except httpx.HTTPError as exc:
        log.warning("route_holds_not_released", project=project, error=str(exc))
