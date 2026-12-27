"""
Tell the API a project version is current, so it releases the routing holds an older version left.

`POST /api/v1/runner/projects/{project}/route-holds/release` (`fact.api.routing_holds`), for a project of the runner's
pools. Best effort: a failure is logged, and the holds wait for the next version made current or a person. It carries this worker's fact version, which the
API records with the build's config version as the key of the project's benchmark points.
"""

from urllib.parse import quote

import httpx
from fact.core.api_paths import api_path
from fact.core.logging import get_logger
from fact.core.version import VERSION

log = get_logger(__name__)


async def release_route_holds(http: httpx.AsyncClient, api_url: str, project: str, build_id: str) -> None:
    """Release the project's routing holds another version than `build_id` (now current) answered."""
    url = api_path(api_url, f"/runner/projects/{quote(project, safe='')}/route-holds/release")
    try:
        (await http.post(url, json={"build_id": build_id, "fact_version": VERSION})).raise_for_status()
    except httpx.HTTPError as exc:
        log.warning("route_holds_not_released", project=project, error=str(exc))
