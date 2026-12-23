"""
Stop a run and start its task again: shared by the breaking upgrade and the cloud upgrade.

Used by `fact.cli.breaking` and `fact.cli.cloud_upgrade`.

A run is asked to stop gracefully on its own version (`POST /runs/{id}/stop`), once per process: it writes its
handoff note and keeps its branch and PR. Once it shows `stopped`, its task starts again as a restart
(`POST /runs` with `restart_of`: the factory's start, which a pool's pause and the project's budget hold; it releases the hold the stop added; the new run resumes the branch,
reuses the PR and gets the note in its task block). A refused start is logged and skipped. A run that ended another way
(merged, closed, needs a person) is not started again.
"""

from collections.abc import Callable

from fact.cli.upgrade_api import OpenRun, UpgradeApi
from fact.core.enums import RunOutcome


class Restarts:
    def __init__(self, api: UpgradeApi, log: Callable[[str], None]) -> None:
        self._api, self._log = api, log
        self._asked: set[str] = set()  # runs asked to stop by this process

    def stop(self, run: OpenRun, reason: str) -> None:
        """Ask the run to stop gracefully, unless this process asked already."""
        if run.run_id not in self._asked:
            self._api.stop(run.run_id, reason)
            self._asked.add(run.run_id)

    def ended_otherwise(self, run: OpenRun, outcome: str | None) -> bool:
        """Whether a run asked to stop ended another way than `stopped` (then logged: its task does not start again)."""
        if outcome == RunOutcome.STOPPED:
            return False
        self._log(f"{run.task_key}: ended {outcome or 'with no outcome'} while stopping; not started again")
        return True

    def start_again(self, run: OpenRun, *, handoff: bool = True) -> str | None:
        """Restart the run's task; return why it was refused (logged), or None."""
        refused = self._api.start(run.task_key, run.project, handoff=handoff, restart_of=run.run_id)
        self._log(f"{run.task_key}: not started again: {refused}" if refused else f"{run.task_key}: started again")
        return refused
