"""
A new config version's repositories, admitted by the API before the control worker serves it.

A project lists only repositories its admins administer (`16-decisions.md`).

`admit` sends the repositories the version's `.fact/project.yaml` lists to `PUT /api/v1/projects/{project}/repositories`
(`fact.api.routers.project_repositories`), which records them once at least one of the project's admins is `admin` on
each it adds. A refusal (409) is a `project` refusal: the version is not served, the current one stays, and the
`error` notification names the repository and the rule. Anything else that fails (GitHub not answering, the API
restarting) decides nothing: a `machine` failure, the version tried again next round.
"""

from urllib.parse import quote

import httpx
from fact.core.project_config import FACT_DIR, PROJECT_FILE
from fact.core.refusals import RefusalClass
from fact.worker.load_errors import LOAD, WorkflowLoadError
from fact.worker.loader import ProjectWorkflows

CONFLICT = 409


async def admit(http: httpx.AsyncClient, api_url: str, version: ProjectWorkflows) -> None:
    """Have the API check and record the version's repositories; `WorkflowLoadError` when it is not admitted now."""
    url = f"{api_url.rstrip('/')}/api/v1/projects/{quote(version.project, safe='')}/repositories"
    body = {"repositories": [r.model_dump(mode="json") for r in version.repositories]}
    try:
        response = await http.put(url, json=body)
    except httpx.HTTPError as exc:
        msg = f"cannot check the repositories of {version.project}'s new version: {exc}"
        raise _refused(version, msg, RefusalClass.MACHINE) from exc
    if response.status_code == CONFLICT:
        detail = str(response.json().get("detail", response.text))
        raise _refused(version, detail, RefusalClass.PROJECT)
    if response.is_error:
        msg = (
            f"cannot check the repositories of {version.project}'s new version: {response.status_code} {response.text}"
        )
        raise _refused(version, msg, RefusalClass.MACHINE)


def _refused(version: ProjectWorkflows, message: str, refusal_class: RefusalClass) -> WorkflowLoadError:
    machine = refusal_class == RefusalClass.MACHINE
    error = WorkflowLoadError(
        message,
        home_sha=version.home_sha,
        refusal_class=refusal_class,
        cause=LOAD if machine else "",
        file=None if machine else f"{FACT_DIR}/{PROJECT_FILE}",
    )
    error.pool = version.pool.name
    return error
