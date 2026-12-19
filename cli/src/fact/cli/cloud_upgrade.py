"""
The cloud upgrade: older versions keep no waiting run alive, and drain within a time limit.

`docs/spec/upgrades.md`, Upgrades, items 4 and 5; run by `fact control` only (local `fact dev --follow` never does
this).

`CloudUpgrade`, a restarter polled by the control worker's supervisor after its `ApiFollower`, checks every
`upgrade.poll_seconds` once the API's version is current here (the newest generation, through its start), reading
`GET /api/v1/upgrade/runs`:

- a run on an older version in a long wait (a gate or a question, the review wait: it holds no slot and
  asks for none) is stopped gracefully on its own version (reason `upgrade`), and its task started again on the current
  one once it shows `stopped` (`fact.cli.restarts`, shared with the breaking upgrade). A run entering a long wait later
  is found at a later check. A run holding a slot (computing, waiting for CI) finishes where it is;
- past `upgrade.drain_limit` (2 h) from when its version stopped being current (recorded with the version), every run
  still open on it is stopped and restarted the same way. However many versions land meanwhile, each counts its own;
- a run not `stopped` `upgrade.stop_limit` (10 min) after it was asked is terminated (`force`): the API records it
  `stopped`, and its task starts again from its pushed branch and PR, with no handoff note.

Once the API's version is current here, each check also tells the API so (`POST /upgrade/breaking/served`): a breaking
upgrade a hosted deploy prepared to that version is then carried out and its tasks start again, and one withdrawn or
expired has its tasks started again on it (`fact.api.breaking_upgrade`). That call failing holds up nothing else.

Each run asked to stop is recorded through the API first (`upgrade_restarts`), with the time it was asked, so a control
worker restarted part way (its disk empty) asks it again, terminates it on time and starts its task. Every time
compared is the API's. The scheduler is never touched. An API that cannot be reached is retried at the next check; a
call failing for one run is logged and retried at the next check, the other runs going on. A start the API refuses
(4xx) is logged, recorded as the run's note and not retried.
"""

import time
from collections.abc import Callable
from datetime import datetime

from fact.cli.generations import Generations
from fact.cli.restarts import Restarts
from fact.cli.supervisor import Changes
from fact.cli.upgrade_api import CloudUpgradeApi, HttpUpgradeApi, UpgradeApiError, UpgradeRun
from fact.core import generations
from fact.core.enums import RunStatus
from fact.core.settings import Settings

REASON = "upgrade"
LONG_WAIT, DRAIN_LIMIT = "long_wait", "drain_limit"


class CloudUpgrade:
    """Restarter: stops the runs older versions hold that should start again on the current one; changes no worker."""

    def __init__(
        self,
        settings: Settings,
        *,
        workers: Generations,
        log: Callable[[str], None],
        api: CloudUpgradeApi | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._workers, self._log, self._clock = workers, log, clock
        self._api: CloudUpgradeApi = api or HttpUpgradeApi()
        self._restarts = Restarts(self._api, log)
        self._drain, self._stop = settings.upgrade.drain_limit, settings.upgrade.stop_limit
        self._interval = settings.upgrade.poll_seconds
        self._next = 0.0

    def __call__(self) -> Changes | None:
        now = self._clock()
        if now < self._next:
            return None
        self._next = now + self._interval
        try:
            self._check()
        except UpgradeApiError as exc:
            self._log(f"upgrade check: {exc}; retrying in {self._interval:g} s")
        return None

    def _check(self) -> None:
        found = self._api.upgrade_runs()
        if not self._current(found.factory_sha):
            return  # the runs start again on the current version: once it is served here
        try:
            self._api.served(found.factory_sha)
        except UpgradeApiError as exc:  # the breaking upgrade's end only: the runs below go on
            self._log(f"breaking upgrade: {exc}; retrying at the next check")
        for run in found.runs:
            try:
                self._handle(run, found.now)
            except UpgradeApiError as exc:  # this run only: the others go on
                self._log(f"{run.run.task_key}: {exc}; retrying at the next check")

    def _current(self, factory_sha: str) -> bool:
        """Whether `factory_sha` is the newest generation's, through its start."""
        newest = generations.newest(self._workers.directory)
        return (
            newest is not None
            and newest.factory == factory_sha
            and generations.started(self._workers.directory, newest.id)
        )

    def _handle(self, run: UpgradeRun, now: datetime) -> None:
        if run.restart is None:
            if run.status != RunStatus.FINISHED and (cause := self._cause(run, now)):
                self._api.record_restart(run.run.run_id, cause)  # first: a restarted control worker finds it
                why = "in a long wait" if cause == LONG_WAIT else f"past the drain limit ({self._drain})"
                self._log(f"{run.run.task_key}: {why} on version {run.factory_sha}: stopping it to start it again")
                self._restarts.stop(run.run, REASON)
            return
        if run.status == RunStatus.FINISHED:
            self._finish(run)
            return
        self._restarts.stop(run.run, REASON)  # again after a restart of the control worker: a repeat is harmless
        if run.restart.forced_at is None and now - run.restart.stop_at >= self._stop:
            self._log(f"{run.run.task_key}: not stopped within the stop limit ({self._stop}): terminating it")
            self._api.stop(run.run.run_id, REASON, force=True)
            self._api.update_restart(run.run.run_id, forced=True)

    def _cause(self, run: UpgradeRun, now: datetime) -> str | None:
        if run.long_wait:
            return LONG_WAIT
        if run.superseded_at is not None and now - run.superseded_at >= self._drain:
            return DRAIN_LIMIT
        return None

    def _finish(self, run: UpgradeRun) -> None:
        """Start the task of a run that showed `stopped` again; one that ended otherwise is only recorded."""
        if self._restarts.ended_otherwise(run.run, run.outcome):
            self._api.update_restart(run.run.run_id, done=True, note=f"ended {run.outcome or 'with no outcome'}")
            return
        forced = run.restart is not None and run.restart.forced_at is not None
        refused = self._restarts.start_again(run.run, handoff=not forced)  # terminated: it wrote no note
        self._api.update_restart(run.run.run_id, done=True, note=refused)
