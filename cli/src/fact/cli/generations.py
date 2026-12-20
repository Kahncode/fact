"""
`fact dev --pinned`'s worker generations: a control worker and a runner per generation that should run.

A generation (`fact.core.generations`) is a factory pin with each project's home SHA, recorded under
`<data_dir>/run/generations/`. What should run: the newest generation, plus every older one with a version Temporal
still needs a worker for (`fact.cli.drainage`: current, ramping or `DRAINING`). Every `CHECK_INTERVAL_S`:

- when `pinned/current` names another pin than the newest generation's (`fact use`, or the follower), a new
  generation is recorded, the API restarts from the new pin and the new generation's worker starts next to the old
  ones; its worker makes its versions current (the follower also adds one of the same pin when a project's home
  branch moves, `add`);
- a newest generation whose control worker exits before it started (`<id>.starting` still there; the control worker
  removes it, and the runner waits for that) failed: it is deleted, so the one before it stays current and newest,
  and the next check tries again (`exited`); a runner whose generation is gone exits and is not started again;
- an older generation that should run and has no worker gets one, from its own pin (after a reboot, say);
- an older generation whose versions are all drained has its workers stopped gracefully, and so has one whose
  versions are all the newest's once that one started (a home commit outside `.fact/` keeps the build ids): the
  newest's worker polls the same build ids.

While the question cannot be answered (`fact.cli.drainage.CannotTell`: Temporal or, for a runner, the API down or
refusing), no older generation is started or stopped. Its reason is logged once, then again only when it changes, and
once the question is answered again.
"""

import time
from collections.abc import Callable, Sequence
from pathlib import Path

from fact.cli.drainage import CannotTell, InUseAnswer, Version
from fact.cli.processes import ChildSpec, RunDir
from fact.cli.supervisor import Changes
from fact.cli.use import PinError, current_pin, factory_checkout
from fact.core import generations
from fact.core.generations import WORKER_PREFIX, Generation, single_worker_name, worker_name, worker_names
from fact.core.process_records import find_process
from fact.core.settings import Settings

CHECK_INTERVAL_S = 15.0

# (its pin's checkout, generation) to its workers' commands: the control worker, then the runner
WorkerSpec = Callable[[Path, Generation], list[ChildSpec]]
ApiSpec = Callable[[Path], list[ChildSpec]]  # a pin's checkout to the API's command and those that follow it (the sync)
InUse = Callable[[Sequence[Version]], InUseAnswer]


class Generations:
    """Called by the supervisor on every poll; returns the workers (and API) to start or stop."""

    def __init__(  # noqa: PLR0913
        self,
        settings: Settings,
        *,
        worker_spec: WorkerSpec,
        api_spec: ApiSpec | None,
        in_use: InUse,
        ready: Callable[[Path], bool],
        log: Callable[[str], None],
        clock: Callable[[], float] = time.monotonic,
        locate: Callable[[str], Path] | None = None,
        current: Callable[[], Path] | None = None,
    ) -> None:
        self._settings, self._worker_spec, self._api_spec = settings, worker_spec, api_spec
        self._in_use, self._ready, self._log, self._clock = in_use, ready, log, clock
        # where a factory SHA's code is, and the one `current` names: `fact use`'s pins, or `fact runner`'s venvs
        self._locate = locate or (lambda sha: factory_checkout(settings, sha))
        self._current = current or (lambda: current_pin(settings))
        self.directory = generations.generations_dir(settings.data_dir)
        self.running: set[str] = set()  # ids of the generations with a worker spec in the supervisor
        self.drained: set[str] = set()  # ids of the older generations the last drainage check found not needed
        self._next = 0.0
        self._missing: set[str] = set()  # pins already reported missing
        self._api_build: str | None = None  # the pin the API runs from
        self._cannot_tell: str | None = None  # why the last drainage check could not be answered, as logged

    def newest(self, checkout: Path) -> Generation:
        """Return the newest generation, first recording one for `checkout` when the newest is of another pin."""
        latest = generations.newest(self.directory)
        if latest is not None and latest.factory == checkout.name:
            return latest
        return generations.create(self.directory, checkout.name)

    def initial(self, checkout: Path, run_dir: RunDir) -> list[ChildSpec]:
        """Return the workers to run at start: the newest generation's, and each older one's still running (to adopt)."""
        newest = self.newest(checkout)
        self._api_build = checkout.name
        records = run_dir.records()
        specs = list(self._worker_spec(checkout, newest))
        self.running = {newest.id}
        for generation in generations.all_generations(self.directory):
            found = [records.get(name) for name in worker_names(generation)]
            if generation.id == newest.id or not any(r is not None and find_process(r) for r in found):
                continue
            if (spec := self._spec(generation)) is not None:
                specs += spec
                self.running.add(generation.id)
        return specs

    def __call__(self) -> Changes | None:
        now = self._clock()
        if now < self._next:
            return None
        self._next = now + CHECK_INTERVAL_S
        start: list[ChildSpec] = []
        self._upgrade(start)
        stop = self._drain(start)
        changes = Changes(tuple(start), tuple(stop))
        return changes or None

    def _spec(self, generation: Generation) -> list[ChildSpec] | None:
        checkout = self._locate(generation.factory)
        if self._ready(checkout):
            return self._worker_spec(checkout, generation)
        if generation.id not in self._missing:
            self._missing.add(generation.id)
            self._log(f"generation {generation.id}: its pin {checkout} is missing or has no .venv; not starting it")
        return None

    def add(self, checkout: Path) -> list[ChildSpec]:
        """
        Record a new generation of `checkout` and return its workers, after the API (and the task sync) when it runs another pin.

        Without `api_spec` (`fact runner`, `fact control`: the API runs elsewhere and leads) only the workers.
        """
        generation = generations.create(self.directory, checkout.name)
        specs = list(self._worker_spec(checkout, generation))
        if self._api_spec is not None and checkout.name != self._api_build:
            self._log(f"pinned {checkout.name[:12]}: restarting the API")
            specs[:0] = self._api_spec(checkout)
            self._api_build = checkout.name
        self._log(f"starting generation {generation.id}")
        self.running.add(generation.id)
        return specs

    def retire_older(self) -> list[str]:
        """Forget every generation but the newest and return their workers to stop (a breaking upgrade, no runs left)."""
        found = generations.all_generations(self.directory)
        for generation in found[:-1]:
            self._log(f"generation {generation.id} is retired by the breaking upgrade: stopping its workers")
            generations.delete(self.directory, generation.id)
            self.running.discard(generation.id)
        return [name for g in found[:-1] for name in worker_names(g)]

    def exited(self, name: str, code: int | None) -> bool:
        """
        Return whether to start a child that exited again: not the newest generation's control worker before it started.

        That generation is deleted, so the one before it stays current; the next check adds it again. Nor a worker of
        a generation no longer recorded: its runner exits once its generation is deleted.
        """
        found = generations.all_generations(self.directory)
        if name.startswith(WORKER_PREFIX) and all(name not in worker_names(g) for g in found):
            return False
        newest = found[-1] if found else None
        if (
            len(found) <= 1
            or newest is None
            or name not in (worker_name(newest, "control"), single_worker_name(newest))
        ):
            return True  # the first generation has none to fall back on: it is started again
        failed, previous = found[-1], found[-2]
        if generations.started(self.directory, failed.id):
            return True
        generations.delete(self.directory, failed.id)
        self.running.discard(failed.id)
        self._log(
            f"generation {failed.id}'s worker failed to start (exit code {code}): generation {previous.id} stays "
            "current; retrying at the next check"
        )
        return False

    def _upgrade(self, start: list[ChildSpec]) -> None:
        """Start a new generation (and the API from its pin) once `pinned/current` names another pin."""
        try:
            checkout = self._current()
        except PinError:
            return
        latest = generations.newest(self.directory)
        if latest is not None and latest.factory == checkout.name:
            if latest.id not in self.running and (spec := self._spec(latest)) is not None:
                self._log(f"generation {latest.id} is the newest: starting its workers")  # after a failed upgrade
                start += spec
                self.running.add(latest.id)
            return
        if not self._ready(checkout):
            return  # `fact use` writes `current` once the pin is synced; a missing venv is reported at its start
        start += self.add(checkout)

    def _drain(self, start: list[ChildSpec]) -> list[str]:
        """Start the older generations that should run and are not; return the workers to stop."""
        found = generations.all_generations(self.directory)
        older = found[:-1]
        versions = [v for g in older for v in g.versions()]
        in_use = self._known(self._in_use(versions))
        if in_use is None:
            return []
        stop: list[str] = []
        drained: set[str] = set()
        latest = found[-1] if found else None
        for generation in older:
            # one with the newest's versions (a home commit outside `.fact/`) leaves them to the newest's worker
            superseded = (
                latest is not None and generations.started(self.directory, latest.id) and latest.supersedes(generation)
            )
            needed = not superseded and any(v in in_use for v in generation.versions())
            if not needed:
                drained.add(generation.id)
            if needed and generation.id not in self.running and (spec := self._spec(generation)) is not None:
                self._log(f"generation {generation.id} still has runs: starting its workers")
                start += spec
                self.running.add(generation.id)
            elif not needed and generation.id in self.running:
                why = "has the newest generation's versions" if superseded else "has no run left"
                self._log(f"generation {generation.id} {why}: stopping its workers")
                stop += worker_names(generation)
                self.running.discard(generation.id)
        self.drained = drained
        return stop

    def _known(self, answer: InUseAnswer) -> set[Version] | None:
        """Return the versions in use, None when the check was not answered: why is logged once, until it changes."""
        if isinstance(answer, CannotTell):
            if answer.reason != self._cannot_tell:
                self._log(f"older generations are neither started nor stopped: {answer.reason}")
                self._cannot_tell = answer.reason
            return None
        if self._cannot_tell is not None:
            self._log("which older versions need a worker can be told again")
            self._cannot_tell = None
        return answer
