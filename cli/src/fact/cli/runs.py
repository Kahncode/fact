"""`fact run`: start a run. The run page in the UI shows, steers and stops runs; gates are answered in the Inbox."""

from typing import Annotated, Any

import httpx
import typer
from fact.cli import api_client

API = "/api/v1"
WORKFLOW_ID_PREFIX = "run-"
HTTP_CONFLICT = 409


def _fail(message: str) -> typer.Exit:
    typer.echo(f"error: {message}", err=True)
    return typer.Exit(1)


def call_api(method: str, path: str, **kwargs: Any) -> Any:  # noqa: ANN401
    """
    Call the API and return its JSON; HTTP errors come back as `httpx.HTTPStatusError` for the caller to read.

    The client retries for a few seconds while the API restarts (`api_client.make_client`); still unreachable, it fails.
    """
    with api_client.make_client() as client:
        try:
            response = client.request(method, path, **kwargs)
        except httpx.HTTPError as e:
            msg = f"cannot reach the API at {client.base_url} ({e}). Is `fact dev` running?"
            raise _fail(msg) from e
    response.raise_for_status()
    try:
        return response.json()
    except ValueError as e:
        msg = f"unexpected API response: {response.text[:200]}"
        raise _fail(msg) from e


def _detail(e: httpx.HTTPStatusError) -> Any:  # noqa: ANN401
    try:
        return e.response.json().get("detail", e.response.text)
    except ValueError, AttributeError:
        return e.response.text


def api_error(e: httpx.HTTPStatusError) -> typer.Exit:
    return _fail(f"API answered {e.response.status_code}: {_detail(e)}")


def run(
    task_key: Annotated[str, typer.Argument(help="Task key, such as task:M1-02 or gh:owner/repo#12.")],
    *,
    force_deps: Annotated[
        bool, typer.Option("--force-deps", help="Start even if dependencies are not done or an ancestor is not ready.")
    ] = False,
    project: Annotated[
        str | None, typer.Option(help="Project holding the task; found from the key if omitted.")
    ] = None,
) -> None:
    """Start the project's workflow for a task."""
    body = {"task_key": task_key, "project": project, "override_deps": force_deps}
    try:
        started = call_api("POST", f"{API}/runs/start", json=body)
    except httpx.HTTPStatusError as e:
        detail = _detail(e)
        if e.response.status_code == HTTP_CONFLICT and isinstance(detail, dict) and "missing_deps" in detail:
            missing = ", ".join(detail["missing_deps"])
            msg = f"{task_key} has unfinished dependencies: {missing}. Use --force-deps to start anyway."
            raise _fail(msg) from e
        if e.response.status_code == HTTP_CONFLICT and isinstance(detail, dict) and "not_ready_ancestor" in detail:
            ancestor = detail["not_ready_ancestor"]
            msg = f"{task_key} is under {ancestor}, which is not marked ready. Use --force-deps to start anyway."
            raise _fail(msg) from e
        raise api_error(e) from e
    typer.echo(f"Started {started['workflow_id']} ({started['workflow_type']}, project {started['project']})")
    typer.echo(f"Run:      {started['run_id']}")
    typer.echo(f"Temporal: {started['temporal_url']}")
