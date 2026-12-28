"""
A runner tells the API it serves the API's version, so its projects' upgrade moves on (`docs/spec/upgrades.md`).

`UpgradeServed`, a restarter polled by `fact runner`'s supervisor after its `ApiFollower`, checks every
`upgrade.poll_seconds` whether the API's version is the newest generation's, through its start. It is: it says so with
the runner's pool tokens (`POST /api/v1/runner/upgrade/served`), and the API does the rest for those projects
(`fact.api.upgrade_restarts`): it stops each run past the drain limit and starts its task again, once however many
runners say it. A project that version refused is served without it, so the API asks Temporal which of them have it
current, and moves on those alone.

`fact dev` never does this: a local factory lets every run end on its own version. A call that fails is logged and made
again at the next check.
"""

import time
from collections.abc import Callable, Mapping

import httpx
import yaml
from fact.cli.api_follow import ApiFollower
from fact.cli.generations import Generations
from fact.cli.supervisor import Changes
from fact.core import generations
from fact.core.api_paths import API_PREFIX
from fact.core.runner_auth import runner_headers, serves_a_pool, token_problem
from fact.core.settings import Settings, reads_runner_home

SERVED_PATH = f"{API_PREFIX}/runner/upgrade/served"


def credential(settings: Settings, machine_id: str | None) -> Callable[[], Mapping[str, str]]:
    """
    Return what gives this runner's headers at each call, with the tokens of the pools it serves by then.

    A runner of a home (`fact runner join`) reads it again: a pool joined since the start is served with no restart
    (`fact.worker.runner_config`), and with none left they carry no credential (`serves_a_pool`). Settings that do not
    read, or lack a token, keep the headers it has.
    """
    held = runner_headers(settings, machine_id)
    if not reads_runner_home() or any(entry.token is not None for entry in settings.runner.pools):
        return lambda: held

    def headers() -> Mapping[str, str]:
        nonlocal held
        try:
            fresh = type(settings)()
        except ValueError, yaml.YAMLError:  # a hand edit half done
            return held
        if not token_problem(fresh):
            held = runner_headers(fresh, machine_id)
        return held

    return headers


class UpgradeServed:
    """Restarter: says which version this runner serves; changes no worker."""

    def __init__(  # noqa: PLR0913
        self,
        settings: Settings,
        *,
        http: httpx.Client,  # without a credential: `headers` gives each call's
        headers: Callable[[], Mapping[str, str]],
        follower: ApiFollower,
        workers: Generations,
        log: Callable[[str], None],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http, self._headers, self._follower, self._workers = http, headers, follower, workers
        self._log, self._clock = log, clock
        self._interval = settings.upgrade.poll_seconds
        self._next = 0.0

    def __call__(self) -> Changes | None:
        now = self._clock()
        if now < self._next:
            return None
        self._next = now + self._interval
        if (served := self._served()) is None:
            return None
        headers = self._headers()
        if not serves_a_pool(headers):
            return None
        try:
            response = self._http.post(SERVED_PATH, json={"factory_sha": served}, headers=dict(headers))
            response.raise_for_status()
        except httpx.HTTPError as exc:
            self._log(f"cannot tell the API which version runs here ({exc}); retrying in {self._interval:g} s")
        return None

    def _served(self) -> str | None:
        """Return the API's version when it is the newest generation's, through its start."""
        latest, newest = self._follower.latest, generations.newest(self._workers.directory)
        if latest is None or newest is None or newest.factory != latest.factory_sha:
            return None
        return newest.factory if generations.started(self._workers.directory, newest.id) else None
