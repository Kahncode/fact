"""
Which of a machine's worker generations advertises its capacity, and the slots the others hold.

Several generations' runners may be alive on one machine during an upgrade (`docs/as-built/upgrades.md`), each under
the same machine id, and the API keeps one row per pool and machine (`fact.api.capacity.record`). So only one of them
advertises (`capacity.Advertiser`): the newest whose heartbeat is on disk. An older generation stands down once a newer
one's heartbeat record (`<data_dir>/run/heartbeats/<generation>.json`) was written within `FRESH`, and advertises again
should that record go stale. A new generation's runner heartbeats only once its control worker is through its start
(`runner_role.wait_started`), so the older one keeps the machine connected until then, and the newer takes over at
its first heartbeat: the machine is never gone in between.

Why on disk and not `generations.newest`: the newest record exists minutes before its runner sends anything (its
control worker starts first), and the machine would show disconnected for that long.

The advertising generation counts the whole machine: the workspaces each other generation still recorded holds
(`<data_dir>/run/slots/<generation>-<project>.<pool>.json`, `slots.Slots`) take a slot and are listed under their
pool. The records of a generation that is gone (its record deleted) take none. A runner run from the source tree
(no generation) is the only one on its machine: it always advertises and counts only its own.
"""

import json
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fact.core import generations
from fact.core.capacity import HEARTBEAT_S
from fact.core.logging import get_logger
from fact.core.runner_home import HEARTBEATS_SUBDIR
from fact.worker.runner_pools import SLOTS_SUBDIR

log = get_logger(__name__)

# a newer generation's heartbeat this recent stands an older one down: two rounds, under the API's `GONE_AFTER`, so
# the older one advertises again before the machine shows gone should the newer one stop
FRESH = timedelta(seconds=2 * HEARTBEAT_S)


def heartbeat_path(data_dir: Path, generation: str | None) -> Path:
    """Where a generation's runner writes its last heartbeat (`capacity.Advertiser`), which `fact runner status` reads."""
    return data_dir / HEARTBEATS_SUBDIR / f"{generation or 'source'}.json"


class MachineGenerations:
    """The worker generations of one machine, as seen by the runner of `generation` (None: run from the source tree)."""

    def __init__(
        self, data_dir: Path, generation: str | None, *, now: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._data_dir, self.generation, self._now = data_dir, generation, now
        self._generations = generations.generations_dir(data_dir)

    def _others(self) -> list[generations.Generation]:
        return [g for g in generations.all_generations(self._generations) if g.id != self.generation]

    def advertises(self) -> bool:
        """Whether this generation's runner advertises the machine: no newer generation's heartbeat is fresh."""
        if self.generation is None:
            return True
        try:
            number = generations.number(self.generation)
            newer = [g.id for g in self._others() if g.number > number]
        except (OSError, generations.GenerationError) as exc:  # advertising keeps the machine connected
            log.warning("generations_unreadable", error=str(exc))
            return True
        return not any(self._fresh(heartbeat_path(self._data_dir, g)) for g in newer)

    def _fresh(self, record: Path) -> bool:
        try:
            sent = datetime.fromisoformat(json.loads(record.read_text(encoding="utf-8"))["sent_at"])
        except OSError, ValueError, KeyError, TypeError:
            return False
        return self._now() - sent <= FRESH

    def held_elsewhere(self) -> dict[str, set[str]]:
        """Return the runs each other recorded generation holds a slot for, by pool slug (`<project>.<pool>`)."""
        if self.generation is None:
            return {}
        found: dict[str, set[str]] = defaultdict(set)
        try:
            others = self._others()
        except OSError as exc:
            log.warning("generations_unreadable", error=str(exc))
            return {}
        folder = self._data_dir / SLOTS_SUBDIR
        for generation in others:
            for path in folder.glob(f"{generation.id}-*.json"):
                found[path.stem.removeprefix(f"{generation.id}-")] |= _runs(path)
        return dict(found)


def _runs(path: Path) -> set[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.warning("slots_unreadable", path=str(path), error=str(exc))
        return set()
    return {str(run_id) for run_id in data} if isinstance(data, dict) else set()
