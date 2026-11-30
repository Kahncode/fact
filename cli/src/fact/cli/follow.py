"""
`fact dev --follow <ref>`: add a worker generation whenever `<ref>` moves.

Every `CHECK_INTERVAL_S` the follower fetches `origin`, resolves `<ref>` and compares it with the newest generation
(`fact.cli.generations`):

- `<ref>` moved: it pins it (`fact use`); the API restarts from the new pin and the new generation's worker starts;
- `<ref>` moved and, with `on="version"`, the fact version at it (`fact.cli.use.fact_version`) differs from the newest
  generation's pin's: the same; a commit that leaves the version alone changes nothing.

A project's home moving needs no generation: the running worker loads a new `.fact/` version by itself
(`fact.worker.config_versions`).

Either way the old generations keep serving their runs: the scheduler is never turned off and no run is waited for,
unless a migration between the newest generation's pin and the new one says `breaking = True`, or their
`API_COMPAT` differs (`fact.core.migration_rules`, `breaking_between`): the new pin is then prepared but not made current, and `fact.cli.breaking` stops the
open runs, upgrades and starts their tasks again. No check runs while a breaking upgrade is in progress.
While the newest generation's worker is not through its start, nothing is added; if it fails to start, `fact dev`
deletes it (`Generations.exited`), the previous one stays current, and the next check tries again. A failed check (git, `uv sync`, the API) is printed and retried at the next one.
"""

import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from fact.cli.breaking import BreakingUpgrade
from fact.cli.generations import Generations
from fact.cli.supervisor import Changes
from fact.cli.upgrade_api import UpgradeApiError
from fact.cli.use import (
    PinError,
    fact_version,
    factory_checkout,
    latest,
    prepare,
    set_current,
)
from fact.core import generations
from fact.core.generations import Generation
from fact.core.migration_rules import breaking_between
from fact.core.settings import REPO_ROOT, Settings

CHECK_INTERVAL_S = 60.0
# what a check can raise: git or uv failing (PinError), a file lock while pinning, the API down as a breaking upgrade
# begins (UpgradeApiError: it reads the scheduler's state before writing `upgrade.json`)
CHECK_ERRORS = (PinError, OSError, UpgradeApiError)

type On = Literal["commit", "version"]  # what moving `<ref>` must change to upgrade: its commit or its fact version


def short(sha: str) -> str:
    return sha[:12]


class Follower:
    """Called by the supervisor on every poll; returns the new generation to start once `ref` moved."""

    def __init__(  # noqa: PLR0913
        self,
        settings: Settings,
        ref: str,
        *,
        uv: str,
        workers: Generations,
        breaking: BreakingUpgrade,
        log: Callable[[str], None],
        repo: Path = REPO_ROOT,
        clock: Callable[[], float] = time.monotonic,
        on: On = "commit",
    ) -> None:
        self._settings, self._ref, self._uv, self._repo, self._on = settings, ref, uv, repo, on
        self._workers, self._breaking, self._log, self._clock = workers, breaking, log, clock
        self._waiting: str | None = None  # the generation whose start a check waits for, reported once
        self._next = clock() + CHECK_INTERVAL_S

    def __call__(self) -> Changes | None:
        now = self._clock()
        if now < self._next:
            return None
        self._next = now + CHECK_INTERVAL_S
        try:
            return self._check()
        except CHECK_ERRORS as exc:
            self._log(f"upgrade check failed: {exc}; retrying in {CHECK_INTERVAL_S:g} s")
            return None

    def _check(self) -> Changes | None:
        if self._breaking.active:
            return None  # it upgrades by itself; checks resume once it is done
        sha = latest(self._ref, self._repo)
        newest = generations.newest(self._workers.directory)
        if newest is None:
            return None  # `fact dev` records one at start
        if not generations.started(self._workers.directory, newest.id):
            if self._waiting != newest.id:
                self._log(f"generation {newest.id} is starting: upgrading once it is up")
                self._waiting = newest.id
            return None
        if sha != newest.factory and (pending := self._pending(newest.factory, sha)):
            self._log(f"{self._ref} moved {pending}: pinning it")
            return self._pin(newest)
        return None

    def _pending(self, pinned: str, sha: str) -> str | None:
        """Describe how `<ref>` moved from `pinned` to `sha` when that upgrades; None when its fact version did not move."""
        if self._on == "commit":
            return f"{short(pinned)} -> {short(sha)}"
        new, old = fact_version(sha, self._repo), fact_version(pinned, self._repo)
        return None if new == old else f"to fact {new} (pinned {old})"

    def _pin(self, newest: Generation) -> Changes | None:
        """Pin the ref and start its generation; a breaking upgrade instead starts `fact.cli.breaking`'s steps."""
        checkout = prepare(self._settings, self._ref, self._uv, self._repo)
        if reasons := breaking_between(factory_checkout(self._settings, newest.factory), checkout):
            self._breaking.begin(checkout.name, reasons)
            return None
        set_current(self._settings, checkout.name)
        return Changes(self._workers.add(checkout))
