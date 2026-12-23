"""
`fact runner` and `fact control` follow the API's version (`docs/spec/upgrades.md`, Upgrades, items 2, 5 and 6).

Every `upgrade.poll_seconds` (60) the follower reads `GET /api/v1/version`: the API's factory SHA, and every version
still holding open runs with the project versions those runs are pinned to (their build ids and home SHAs). When the
API's SHA is not the newest generation's, it prepares that SHA (a packaged runner installs its packages,
`fact.cli.version_venvs`; the control worker, and a runner run from a checkout of fact, pin a checkout,
`fact.cli.worker_pins`) and starts its generation next to
the running ones, as `fact dev --follow` does (`fact.cli.generations`); the old generations keep serving their runs
and stop once Temporal reports their versions drained, as under `fact dev`.

At start, on an empty disk too (the control worker's image after a crash or a redeploy), it first pins and records a
generation for each older version with open runs that no generation on disk is of, its record holding the project
versions the runs are pinned to, so its worker loads exactly those (a graceful stop needs the run's own workflow code),
then the API's version, newest. A runner records nothing in its generation (its control worker does, elsewhere), so
in runner mode each older generation's record also gains every pinned version the API lists for its factory SHA, at
each check: that is what its drainage is asked about. In runner mode the follower also marks each generation started,
which a runner waits for and no control worker on this machine would do.

A failed check (the API down, git, uv) is logged and retried at the next one; so is an older version start()
cannot pin, once the API's version started: when it is served, the API's version starts again, newest. While the
newest generation's control worker is not through its start, nothing is added.
"""

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import httpx
from fact.cli import use
from fact.cli.drainage import Version
from fact.cli.generations import Generations
from fact.cli.processes import ChildSpec, RunDir
from fact.cli.supervisor import Changes
from fact.cli.use import PinError
from fact.core import generations
from fact.core.activity_contract import workflow_queue
from fact.core.builtin_workflows import builtin_queue
from fact.core.factory_sha import UNKNOWN
from fact.core.generations import Generation
from fact.core.settings import Settings

VERSION_PATH = "/api/v1/version"
READ_ERRORS = (httpx.HTTPError, ValueError, KeyError, TypeError)  # the API down or answering something else
CHECK_ERRORS = (PinError, OSError)


@dataclass(frozen=True)
class Pinned:
    """A project version open runs are pinned to; `built_in`: fact's built-in workflows served for the project."""

    project: str
    build_id: str
    home_sha: str | None
    config_version: str | None
    built_in: bool = False

    @property
    def version(self) -> Version:
        return builtin_queue(self.project) if self.built_in else workflow_queue(self.project), self.build_id


def _pinned(body: Any) -> Pinned:  # noqa: ANN401 - the API's JSON
    built_in = bool(body.get("built_in", False))
    return Pinned(body["project"], body["build_id"], body.get("home_sha"), body.get("config_version"), built_in)


@dataclass(frozen=True)
class OpenVersion:
    factory_sha: str  # whole, or the 12 characters of the runs' build ids
    pinned: tuple[Pinned, ...]

    def of(self, generation: Generation) -> bool:
        return generation.factory.startswith(self.factory_sha)


@dataclass(frozen=True)
class ApiVersion:
    factory_sha: str
    fact_version: str
    open: tuple[OpenVersion, ...]

    def pinned_to(self, generation: Generation) -> list[Pinned]:
        return [p for v in self.open if v.of(generation) for p in v.pinned]


def parse(body: Any) -> ApiVersion:  # noqa: ANN401 - the API's JSON
    """Read `GET /api/v1/version`'s answer; `KeyError` or `TypeError` when it is not one."""
    found = tuple(
        OpenVersion(
            str(v["factory_sha"]),
            tuple(_pinned(p) for p in v["pinned"]),
        )
        for v in body["open"]
    )
    return ApiVersion(str(body["factory_sha"]), str(body["fact_version"]), found)


def reader(http: httpx.Client) -> Callable[[], ApiVersion]:
    def read() -> ApiVersion:
        response = http.get(VERSION_PATH)
        response.raise_for_status()
        return parse(response.json())

    return read


def with_pins(generation: Generation, pinned: Sequence[Pinned], *, newest: bool = False) -> Generation:
    """
    Return the record with every pinned project version it does not serve yet; one without a home SHA is skipped.

    An older generation serves only its recorded projects, so the first version of each goes in `projects`, others in
    `draining`. The newest loads each project at its head, then records it: its pinned versions all go in `draining`.
    A built-in one goes in `builtins`: the generation's own code, never a SHA of the project's home.
    """
    projects, configs = dict(generation.projects), dict(generation.configs)
    draining = {project: dict(shas) for project, shas in generation.draining.items()}
    builtins = dict(generation.builtins)
    served = set(generation.versions())
    for pin in pinned:
        if pin.home_sha is None or pin.config_version is None or pin.version in served:
            continue
        served.add(pin.version)
        if pin.built_in:
            builtins[pin.project] = pin.config_version
        elif newest or pin.project in projects:
            draining.setdefault(pin.project, {})[pin.home_sha] = pin.config_version
        else:
            projects[pin.project], configs[pin.project] = pin.home_sha, pin.config_version
    return replace(generation, projects=projects, configs=configs, draining=draining, builtins=builtins)


class ApiFollower:
    """Called by the supervisor on every poll; returns the new generation to start once the API's version moved."""

    def __init__(  # noqa: PLR0913
        self,
        settings: Settings,
        *,
        read: Callable[[], ApiVersion],
        prepare: Callable[[str], Path],
        workers: Generations,
        runner: bool,
        log: Callable[[str], None],
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        set_current: Callable[[str], None] | None = None,
    ) -> None:
        self._settings, self._read, self._prepare, self._workers = settings, read, prepare, workers
        # names the version followed now: `pinned/current` (`fact control`), or a runner's `versions/current`
        self._set_current = set_current or (lambda sha: use.set_current(settings, sha))
        self._runner, self._log, self._clock, self._sleep = runner, log, clock, sleep
        self._interval = settings.upgrade.poll_seconds
        self._next = clock() + self._interval
        self._waiting: str | None = None  # the generation whose start a check waits for, reported once
        self.latest: ApiVersion | None = None
        self._pending: dict[str, OpenVersion] = {}  # older versions with open runs start() could not serve yet

    @property
    def _directory(self) -> Path:
        return self._workers.directory

    def start(self, run_dir: RunDir) -> list[ChildSpec]:
        """Pin and record what should run (older versions with open runs, then the API's); return the workers."""
        version = self._first_read()
        found = generations.all_generations(self._directory)
        for older in version.open:
            if older.factory_sha == version.factory_sha or any(older.of(g) for g in found):
                continue
            try:
                self._serve_older(older)
            except CHECK_ERRORS as exc:  # never keeps the API's version from starting
                self._log(f"cannot serve version {older.factory_sha[:12]} ({exc}); retrying in {self._interval:g} s")
                self._pending[older.factory_sha] = older
        checkout = self._prepare(version.factory_sha)
        self._set_current(checkout.name)
        known = {g.id for g in generations.all_generations(self._directory)}
        specs = self._workers.initial(checkout, run_dir)
        newest = generations.newest(self._directory)
        if newest is not None and newest.id not in known:  # recorded now: the API's open runs on it are pinned too
            generations.write(self._directory, with_pins(newest, version.pinned_to(newest), newest=True))
        self._settle()
        return specs

    def _serve_older(self, older: OpenVersion) -> None:
        """Pin and record a generation of an older version with open runs, its record holding their versions."""
        checkout = self._prepare(older.factory_sha)
        generation = generations.create(self._directory, checkout.name)
        generations.write(self._directory, with_pins(generation, older.pinned))
        generations.mark_started(self._directory, generation.id)  # an older one: none waits for it
        self._log(f"version {checkout.name[:12]} still has open runs: serving it as generation {generation.id}")

    def _retry_older(self, version: ApiVersion) -> bool:
        """
        Retry each older version start() could not serve, while it still has open runs; return whether one is served.

        A generation recorded now is newer than the API's: the caller then starts the API's version again, newest.
        """
        found = generations.all_generations(self._directory)
        still = {v.factory_sha: v for v in version.open}
        served = False
        for sha in list(self._pending):
            older = still.get(sha)
            if older is None or any(older.of(g) for g in found):
                del self._pending[sha]  # its runs ended, or it is served already
                continue
            try:
                self._serve_older(older)
            except CHECK_ERRORS as exc:
                self._log(f"cannot serve version {sha[:12]} ({exc}); retrying in {self._interval:g} s")
                continue
            del self._pending[sha]
            served = True
        return served

    def _first_read(self) -> ApiVersion:
        while True:
            try:
                version = self._read()
            except READ_ERRORS as exc:
                self._log(f"cannot read the API's version ({exc}); retrying in {self._interval:g} s")
                self._sleep(self._interval)
                continue
            if version.factory_sha != UNKNOWN:
                self.latest = version
                return version
            self._log(f"the API does not know its factory SHA; retrying in {self._interval:g} s")
            self._sleep(self._interval)

    def __call__(self) -> Changes | None:
        now = self._clock()
        if now < self._next:
            return None
        self._next = now + self._interval
        try:
            version = self._read()
        except READ_ERRORS as exc:
            self._log(f"cannot read the API's version ({exc}); retrying in {self._interval:g} s")
            return None
        self.latest = version
        try:
            return self._check(version)
        except CHECK_ERRORS as exc:
            self._log(f"upgrade to {version.factory_sha[:12]} failed: {exc}; retrying in {self._interval:g} s")
            return None
        finally:
            self._settle()

    def _check(self, version: ApiVersion) -> Changes | None:
        newest = generations.newest(self._directory)
        if newest is None or version.factory_sha == UNKNOWN:
            return None
        if version.factory_sha == newest.factory and not self._pending:
            return None
        if not generations.started(self._directory, newest.id):
            if self._waiting != newest.id:
                self._log(f"generation {newest.id} is starting: upgrading once it is up")
                self._waiting = newest.id
            return None
        if not self._retry_older(version) and version.factory_sha == newest.factory:
            return None
        self._log(f"the API runs fact {version.fact_version} ({version.factory_sha[:12]}): starting it")
        checkout = self._prepare(version.factory_sha)
        self._set_current(checkout.name)
        return Changes(self._workers.add(checkout))

    def _settle(self) -> None:
        """In runner mode: add the API's pinned versions to each older record, and mark every generation started."""
        if not self._runner or self.latest is None:
            return
        found = generations.all_generations(self._directory)
        for generation in found[:-1]:
            updated = with_pins(generation, self.latest.pinned_to(generation))
            if updated != generation:
                generations.write(self._directory, updated)
        for generation in found:
            generations.mark_started(self._directory, generation.id)
