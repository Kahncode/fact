"""
The API calls a local breaking upgrade makes (`fact.cli.breaking`): the scheduler switch, the open runs, stop and start.

Each call is one attempt: the supervisor's loop must not wait on an API that restarts, so a failure raises
`UpgradeApiError` and the upgrade tries again at its next check.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol
from urllib.parse import quote

import httpx
from fact.cli import api_client
from fact.core.api_paths import API_PREFIX
from fact.core.enums import RunStatus

HTTP_CONFLICT = 409
RUNS_PAGE = 200  # the most `GET /runs` lists at once


class UpgradeApiError(RuntimeError):
    """The API could not be reached or refused a call; try again later."""


@dataclass(frozen=True)
class OpenRun:
    run_id: str
    task_key: str
    project: str


class UpgradeApi(Protocol):
    def scheduler_on(self) -> bool: ...
    def set_scheduler(self, *, on: bool) -> None: ...
    def open_runs(self) -> list[OpenRun]: ...
    def stop(self, run_id: str, reason: str) -> None: ...
    def outcome(self, run_id: str) -> str | None: ...
    def start(self, task_key: str, project: str, *, restart_of: str | None = None) -> str | None: ...


class HttpUpgradeApi:
    """`UpgradeApi` over HTTP, through the CLI's client (`api_client.make_client`) without its retries."""

    def _call(self, method: str, path: str, **kwargs: Any) -> httpx.Response:  # noqa: ANN401
        try:
            with api_client.make_client(None) as client:
                return client.request(method, f"{API_PREFIX}{path}", **kwargs)
        except httpx.HTTPError as exc:
            msg = f"cannot reach the API ({exc})"
            raise UpgradeApiError(msg) from exc

    def _json(self, method: str, path: str, **kwargs: Any) -> Any:  # noqa: ANN401
        response = self._call(method, path, **kwargs)
        if response.is_error:
            msg = f"{method} {path} answered {response.status_code}: {response.text[:300]}"
            raise UpgradeApiError(msg)
        return response.json()

    def scheduler_on(self) -> bool:
        return bool(self._json("GET", "/scheduler")["on"])

    def set_scheduler(self, *, on: bool) -> None:
        self._json("POST", "/scheduler/on" if on else "/scheduler/off")

    def open_runs(self) -> list[OpenRun]:
        """Every registered project's open runs, paused ones included (the registry is the API's)."""
        found: list[OpenRun] = []
        for project in [p["name"] for p in self._json("GET", "/projects")]:
            found += [OpenRun(r["id"], r["task_key"], project) for r in self._open_rows(project)]
        return found

    def _open_rows(self, project: str) -> list[dict[str, Any]]:
        """
        Every open run of the project, paging on `created_at` (newest first) rather than an offset.

        One listing, not one per status: a run that changes status between two listings could be missed by both.
        An offset would skip a run when another one finishes between two pages; `until` does not shift. It is
        strict, so each page asks up to a microsecond past the last row's time and drops the rows already seen.

        During the upgrade the API is still the older version, which may not know `open` and then lists every run, the
        finished ones last: they are left out, and the first one ends the listing.
        """
        found: dict[str, dict[str, Any]] = {}
        params: dict[str, Any] = {"project": project, "open": True, "limit": RUNS_PAGE}
        while True:
            page = self._json("GET", "/runs", params=params)
            still_open = [r for r in page if r["status"] != RunStatus.FINISHED]
            new = [r for r in still_open if r["id"] not in found]
            found |= {r["id"]: r for r in new}
            if len(still_open) < RUNS_PAGE or not new:
                return list(found.values())
            until = datetime.fromisoformat(page[-1]["created_at"]) + timedelta(microseconds=1)
            params["until"] = until.isoformat()

    def stop(self, run_id: str, reason: str) -> None:
        """Ask the run to stop; one already ended (409) needs nothing more."""
        response = self._call("POST", f"/runs/{quote(run_id, safe='')}/stop", json={"reason": reason})
        if response.is_error and response.status_code != HTTP_CONFLICT:
            msg = f"stopping {run_id} answered {response.status_code}: {response.text[:300]}"
            raise UpgradeApiError(msg)

    def outcome(self, run_id: str) -> str | None:
        """Return the run's outcome once it finished (`stopped` or another), or None while it is open."""
        run = self._json("GET", f"/runs/{quote(run_id, safe='')}")
        return (run["outcome"] or "") if run["status"] == RunStatus.FINISHED else None

    def start(self, task_key: str, project: str, *, restart_of: str | None = None) -> str | None:
        """
        Start the task (`POST /runs` with `override_deps`); return why it was refused (4xx), or None.

        `restart_of`: the run it starts again, which makes it the factory's start and not a person's: a pool's pause and
        the project's budget hold it, and the new run keeps that run's forced variant (`RunStart.restart_of`).

        A refused start is not retried: the task already has a run (started before a crash), was closed meanwhile, or
        cannot start (its project's config is broken, the project is gone). A server error raises: tried again later.
        """
        body = {
            "task_key": task_key,
            "project": project,
            "override_deps": True,
            "restart_of": restart_of,
        }
        response = self._call("POST", "/runs", json=body)
        if response.is_client_error:
            return response.text[:300]
        if response.is_error:
            msg = f"starting {task_key} answered {response.status_code}: {response.text[:300]}"
            raise UpgradeApiError(msg)
        return None
