"""
A new config version's repositories, recorded by the API before the runner serves it.

`admit` sends the repositories the version's `.fact/project.yaml` lists to
`PUT /api/v1/runner/projects/{project}/repositories` (a runner: its pool tokens pass it for its pools' projects only,
`fact.api.routers.runner_projects`), or the service's `PUT /api/v1/projects/{project}/repositories`
(`fact.api.routers.project_repositories`), which record them, with the repository base it names: one the version adds waits for an admin of it to confirm
it in the project's Settings, and no run gets a token for it until then (`docs/spec/19-cloud.md`, A repository is
confirmed once), so the version is served all the same. A call that fails (the API restarting) decides nothing: a
`machine` failure, the version tried again next round.
"""

from urllib.parse import quote

import httpx
from fact.core.refusals import RefusalClass
from fact.worker.load_errors import LOAD, WorkflowLoadError
from fact.worker.loader import ProjectWorkflows


async def admit(http: httpx.AsyncClient, api_url: str, version: ProjectWorkflows, *, runner: bool = True) -> None:
    """Have the API record the version's repositories; `WorkflowLoadError` when it cannot now."""
    prefix = "/api/v1/runner/projects/" if runner else "/api/v1/projects/"
    url = f"{api_url.rstrip('/')}{prefix}{quote(version.project, safe='')}/repositories"
    base = version.base
    body = {
        "repositories": [r.model_dump(mode="json") for r in version.repositories],
        # its repository base, whose pushes the API then records (`fact.api.config_pushes`); None for none or `stock`
        "base": None if base is None or base.stock else {"repo": base.repo, "ref": base.ref},
    }
    try:
        response = await http.put(url, json=body)
    except httpx.HTTPError as exc:
        raise _refused(version, f"cannot record the repositories of {version.project}'s new version: {exc}") from exc
    if response.is_error:
        msg = (
            f"cannot record the repositories of {version.project}'s new version: {response.status_code} {response.text}"
        )
        raise _refused(version, msg)


def _refused(version: ProjectWorkflows, message: str) -> WorkflowLoadError:
    error = WorkflowLoadError(message, home_sha=version.home_sha, refusal_class=RefusalClass.MACHINE, cause=LOAD)
    error.pool = version.pool.name
    return error
