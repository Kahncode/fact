"""
GitHub Actions calls of a `github` runner pool (`docs/spec/github-runners.md`, GitHub runners).

The App dispatches the project's runner workflow (`workflow_dispatch`, which needs `actions: write`) with the run id,
the factory SHA and the home SHA as its only inputs: they are public on a public repository, so never a secret. GitHub
answers a dispatch without the Actions run it created, so the run is found by its name: the runner workflow names
each run after its run id (`run-name: fact run ${{ inputs.run_id }}`, `run_name`), which the list of the workflow's
runs shows as `display_title`.
"""

from typing import Any

import httpx
from fact.core.github.app_models import split_full_name
from fact.core.github.client import GitHubError, GitHubNotFoundError

WORKFLOWS_DIR = ".github/workflows"
CONFLICT = 409  # cancelling an Actions run that already completed
RUNS_PAGE = 50  # the newest dispatched runs of the workflow searched for the run's job


def run_name(run_id: str) -> str:
    """Return the name the runner workflow gives the Actions run of fact run `run_id` (its `run-name`)."""
    return f"fact run {run_id}"


def dispatch_inputs(run_id: str, factory_sha: str, home_sha: str) -> dict[str, str]:
    """Return the runner workflow's inputs: these three and nothing else, as no secret may be one."""
    return {"run_id": run_id, "factory_sha": factory_sha, "home_sha": home_sha}


def _workflow_path(full_name: str, workflow: str) -> str:
    owner, repo = split_full_name(full_name)
    return f"/repos/{owner}/{repo}/actions/workflows/{workflow}"


async def dispatch_workflow(
    client: httpx.AsyncClient, full_name: str, workflow: str, ref: str, inputs: dict[str, str]
) -> None:
    """Dispatch `workflow` of `full_name` on `ref` with `inputs`."""
    await client.post(f"{_workflow_path(full_name, workflow)}/dispatches", json={"ref": ref, "inputs": inputs})


async def find_run(client: httpx.AsyncClient, full_name: str, workflow: str, run_id: str, after: int = 0) -> int | None:
    """
    Return the id of the Actions run `workflow` was dispatched as for fact run `run_id`, None while there is none.

    One up to `after` is a job the run left for another pool (GitHub's ids grow): never the one looked for.
    """
    params: dict[str, Any] = {"event": "workflow_dispatch", "per_page": RUNS_PAGE}
    try:
        body = (await client.get(f"{_workflow_path(full_name, workflow)}/runs", params=params)).json()
    except GitHubNotFoundError:
        return None  # the workflow file is not on the default branch (yet): nothing was dispatched
    name = run_name(run_id)
    found = [int(r["id"]) for r in body.get("workflow_runs", []) if r.get("display_title") == name]
    return min((each for each in found if each > after), default=None)  # the first one, should two have been dispatched


async def cancel_run(client: httpx.AsyncClient, full_name: str, actions_run_id: int) -> bool:
    """Cancel Actions run `actions_run_id`; False when it had already completed (GitHub answers 409)."""
    owner, repo = split_full_name(full_name)
    try:
        await client.post(f"/repos/{owner}/{repo}/actions/runs/{actions_run_id}/cancel")
    except GitHubError as exc:
        if exc.status_code == CONFLICT:
            return False
        raise
    return True


async def workflow_exists(client: httpx.AsyncClient, full_name: str, workflow: str, ref: str) -> bool:
    """Whether `.github/workflows/<workflow>` exists on `ref` of `full_name`."""
    owner, repo = split_full_name(full_name)
    try:
        await client.get(f"/repos/{owner}/{repo}/contents/{WORKFLOWS_DIR}/{workflow}", params={"ref": ref})
    except GitHubNotFoundError:
        return False
    return True
