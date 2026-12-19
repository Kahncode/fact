"""
A runner's and the control worker's supervisor removes by itself what drained versions and ended runs leave.

`DrainedCleanup` is polled by the supervisor after `Generations` (`fact.cli.runner_follow`). On every poll it forgets
each generation `Generations` found drained once none of its workers is alive (its record goes; quick, on the
supervisor's loop). The removals themselves (`fact.cli.leftovers.sweep`) run in a thread of their own, every
`SWEEP_INTERVAL_S` and as soon as a generation was forgotten, one pass at a time: a slow removal never holds the
supervisor's loop, a new version's start or the workers' heartbeats (sent by the workers themselves). A pass that
fails is logged and the next one tries again, and the supervisor exiting part way through one leaves nothing taken
for a version (every removal renames first). Nothing a pass needs is kept in memory: it reads the records on disk.
"""

import threading
import time
from collections.abc import Callable

from fact.cli.generations import Generations
from fact.cli.processes import RunDir
from fact.cli.supervisor import Changes
from fact.core import generations
from fact.core.generations import worker_names
from fact.core.process_records import find_process

SWEEP_INTERVAL_S = 600.0


def in_background(work: Callable[[], None]) -> None:
    """Run `work` in a daemon thread: the supervisor exiting never waits for a removal."""
    threading.Thread(target=work, name="fact-cleanup", daemon=True).start()


class DrainedCleanup:
    """Restarter: forgets the drained generations and has their leftovers removed; changes no worker."""

    def __init__(  # noqa: PLR0913
        self,
        *,
        workers: Generations,
        run_dir: RunDir,
        sweep: Callable[[], None],
        log: Callable[[str], None],
        clock: Callable[[], float] = time.monotonic,
        start: Callable[[Callable[[], None]], None] | None = None,
    ) -> None:
        self._workers, self._run_dir, self._sweep, self._log, self._clock = workers, run_dir, sweep, log, clock
        self._start = start or in_background
        self._next = 0.0  # a first pass at once: what an earlier run of the supervisor left
        self._busy = False  # a pass is under way, in its thread

    def __call__(self) -> Changes | None:
        if self._forget_drained():
            self._next = 0.0
        now = self._clock()
        if self._busy or now < self._next:
            return None
        self._next = now + SWEEP_INTERVAL_S
        self._busy = True
        self._start(self._pass)
        return None

    def _forget_drained(self) -> bool:
        """Delete the record of each drained generation none of whose workers is alive; return whether one went."""
        directory = self._workers.directory
        records = self._run_dir.records()
        forgot = False
        for generation in generations.all_generations(directory):
            if generation.id not in self._workers.drained or generation.id in self._workers.running:
                continue
            found = [records.get(name) for name in worker_names(generation)]
            if any(r is not None and find_process(r) is not None for r in found):
                continue  # still stopping gracefully
            generations.delete(directory, generation.id)
            self._log(f"generation {generation.id} is drained: removing it")
            forgot = True
        return forgot

    def _pass(self) -> None:
        try:
            self._sweep()
        except Exception as exc:  # noqa: BLE001 - logged, and the next pass tries again
            self._log(f"cleanup failed ({exc!r}); retrying in {SWEEP_INTERVAL_S:g} s")
        finally:
            self._busy = False
