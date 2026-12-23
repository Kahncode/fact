"""
The API calls an upgrade makes: the scheduler switch, the open runs, stop and start, and the cloud upgrade's records.

`fact.cli.breaking` uses the first; `fact.cli.cloud_upgrade` also reads the runs on older versions and records what
it did with each (`GET /upgrade/runs`), and says which version it serves (`POST /upgrade/breaking/served`).

Each call is one attempt: the supervisor's loop must not wait on an API that restarts, so a failure raises
`UpgradeApiError` and the upgrade tries again at its next check.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol
from urllib.parse import quote

import httpx
from fact.cli import api_client
from fact.core.enums import RunStatus

API = "/api/v1"
HTTP_CONFLICT = 409
OPEN_STATUSES = (RunStatus.QUEUED, RunStatus.RUNNING, RunStatus.WAITING)
RUNS_PAGE = 200  # the most `GET /runs` lists at once


class UpgradeApiError(RuntimeError):
    """The API could not be reached or refused a call; try again later."""


@dataclass(frozen=True)
class OpenRun:
    run_id: str
    task_key: str
    project: str


@dataclass(frozen=True)
class Restart:
    """The cloud upgrade's record of a run it asked to stop."""

    cause: str  # `drain_limit`
    stop_at: datetime  # the API's time: the stop limit counts from it
    forced_at: datetime | None


@dataclass(frozen=True)
class UpgradeRun:
    """A run on an older version than the API's, or one the cloud upgrade stopped and has not restarted yet."""

    run: OpenRun
    status: str
    outcome: str | None
    factory_sha: str  # the 12 characters of its build id
    superseded_at: datetime | None  # when its version stopped being current
    restart: Restart | None


@dataclass(frozen=True)
class UpgradeRuns:
    now: datetime  # the API's clock
    factory_sha: str  # the API's version
    runs: list[UpgradeRun]


class UpgradeApi(Protocol):
    def scheduler_on(self) -> bool: ...
    def set_scheduler(self, *, on: bool) -> None: ...
    def open_runs(self) -> list[OpenRun]: ...
    def stop(self, run_id: str, reason: str, *, force: bool = False) -> None: ...
    def outcome(self, run_id: str) -> str | None: ...
    def start(
        self, task_key: str, project: str, *, handoff: bool = True, restart_of: str | None = None
    ) -> str | None: ...


class CloudUpgradeApi(UpgradeApi, Protocol):
    def upgrade_runs(self) -> UpgradeRuns: ...
    def record_restart(self, run_id: str, cause: str) -> None: ...
    def update_restart(
        self, run_id: str, *, forced: bool = False, done: bool = False, note: str | None = None
    ) -> None: ...
    def served(self, factory_sha: str) -> None: ...


class HttpUpgradeApi:
    """`UpgradeApi` over HTTP, through the CLI's client (`api_client.make_client`) without its retries."""

    def _call(self, method: str, path: str, **kwargs: Any) -> httpx.Response:  # noqa: ANN401
        try:
            with api_client.make_client(None) as client:
                return client.request(method, f"{API}{path}", **kwargs)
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
        """Every registered project's open runs (the registry is the API's)."""
        found: list[OpenRun] = []
        for project in [p["name"] for p in self._json("GET", "/projects")]:
            for status in OPEN_STATUSES:
                found += [OpenRun(r["id"], r["task_key"], project) for r in self._all_runs(project, status)]
        return found

    def _all_runs(self, project: str, status: RunStatus) -> list[dict[str, Any]]:
        """
        Every run of the project with this status, paging on `created_at` (newest first) rather than an offset.

        An offset would skip a run when another one leaves the status between two pages; `until` does not shift. It is
        strict, so each page asks up to a microsecond past the last row's time and drops the rows already seen.
        """
        found: dict[str, dict[str, Any]] = {}
        params: dict[str, Any] = {"project": project, "status": status.value, "limit": RUNS_PAGE}
        while True:
            page = self._json("GET", "/runs", params=params)
            new = [r for r in page if r["id"] not in found]
            found |= {r["id"]: r for r in new}
            if len(page) < RUNS_PAGE or not new:
                return list(found.values())
            until = datetime.fromisoformat(page[-1]["created_at"]) + timedelta(microseconds=1)
            params["until"] = until.isoformat()

    def stop(self, run_id: str, reason: str, *, force: bool = False) -> None:
        """Ask the run to stop (with `force`, terminate it); one already ended (409) needs nothing more."""
        body = {"reason": reason, "force": force}
        response = self._call("POST", f"/runs/{quote(run_id, safe='')}/stop", json=body)
        if response.is_error and response.status_code != HTTP_CONFLICT:
            msg = f"stopping {run_id} answered {response.status_code}: {response.text[:300]}"
            raise UpgradeApiError(msg)

    def outcome(self, run_id: str) -> str | None:
        """Return the run's outcome once it finished (`stopped` or another), or None while it is open."""
        run = self._json("GET", f"/runs/{quote(run_id, safe='')}")
        return (run["outcome"] or "") if run["status"] == RunStatus.FINISHED else None

    def start(self, task_key: str, project: str, *, handoff: bool = True, restart_of: str | None = None) -> str | None:
        """
        Start the task (`POST /runs` with `override_deps`); return why it was refused (4xx), or None.

        `restart_of`: the run it starts again, which makes it the factory's start and not a person's: a pool's pause and
        the project's budget hold it, and the new run keeps that run's forced variant (`RunStart.restart_of`).

        A refused start is not retried: the task already has a run (started before a crash), was closed meanwhile, or
        cannot start (its project's config is broken, its project is gone). A server error raises: tried again later.
        Without `handoff`, the new run gets no handoff note (after a forced stop).
        """
        body = {
            "task_key": task_key,
            "project": project,
            "override_deps": True,
            "handoff": handoff,
            "restart_of": restart_of,
        }
        response = self._call("POST", "/runs", json=body)
        if response.is_client_error:
            return response.text[:300]
        if response.is_error:
            msg = f"starting {task_key} answered {response.status_code}: {response.text[:300]}"
            raise UpgradeApiError(msg)
        return None

    def upgrade_runs(self) -> UpgradeRuns:
        body = self._json("GET", "/upgrade/runs")
        return UpgradeRuns(_time(body["now"]), body["factory_sha"], [_upgrade_run(r) for r in body["runs"]])

    def record_restart(self, run_id: str, cause: str) -> None:
        self._json("POST", f"/upgrade/runs/{quote(run_id, safe='')}/restart", json={"cause": cause})

    def update_restart(self, run_id: str, *, forced: bool = False, done: bool = False, note: str | None = None) -> None:
        body = {"forced": forced, "done": done, "note": note}
        self._json("PATCH", f"/upgrade/runs/{quote(run_id, safe='')}/restart", json=body)

    def served(self, factory_sha: str) -> None:
        """Say that this control worker serves `factory_sha`: a breaking upgrade to it is carried out."""
        self._json("POST", "/upgrade/breaking/served", json={"factory_sha": factory_sha})


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _upgrade_run(row: dict[str, Any]) -> UpgradeRun:
    restart = row["restart"]
    return UpgradeRun(
        run=OpenRun(row["run_id"], row["task_key"], row["project"]),
        status=row["status"],
        outcome=row["outcome"],
        factory_sha=row["factory_sha"],
        superseded_at=None if row["superseded_at"] is None else _time(row["superseded_at"]),
        restart=(
            None
            if restart is None
            else Restart(
                restart["cause"],
                _time(restart["stop_at"]),
                None if restart["forced_at"] is None else _time(restart["forced_at"]),
            )
        ),
    )
