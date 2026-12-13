"""
Tell the API a project version is current, so it releases the routing holds an older version left.

`POST /api/v1/projects/{project}/route-holds/release` (the control worker, for the factory project), or a runner's
`POST /api/v1/runner/projects/{project}/route-holds/release` (`runner=True`: a project of its pools), `fact.api.routing_holds`. Best effort: a failure is logged,
and the holds wait for the next version made current or a person. It carries this worker's fact version, which the
API records with the build's config version as the key of the project's benchmark points.
"""

from urllib.parse import quote

import httpx
from fact.core.logging import get_logger
from fact.core.version import VERSION

log = get_logger(__name__)


async def release_route_holds(
    http: httpx.AsyncClient, api_url: str, project: str, build_id: str, *, runner: bool = False
) -> None:
    """Release the project's routing holds another version than `build_id` (now current) answered."""
    scope = "runner/projects" if runner else "projects"
    url = f"{api_url.rstrip('/')}/api/v1/{scope}/{quote(project, safe='')}/route-holds/release"
    try:
        (await http.post(url, json={"build_id": build_id, "fact_version": VERSION})).raise_for_status()
    except httpx.HTTPError as exc:
        log.warning("route_holds_not_released", project=project, error=str(exc))
