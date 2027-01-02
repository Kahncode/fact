"""
A runner pool's live capacity: the free slots its connected runners advertise (`docs/spec/hosting.md`).

Every `HEARTBEAT_S` a runner sends `PUT /api/v1/runner/heartbeat` (`fact.worker.capacity`): its machine id, and for
each pool it serves how it runs it (`type`), its machine's slots and how many are free, whether other pools share them, and `hold` while it holds its slots (Docker unavailable on a
`docker` pool, or not running the project: then with a `serving_state`), with the ids of the runs holding its slots, its fact version and how each harness the machine runs signs in
(`SignIn`, never a value), with the names of the secrets its project's harness values reference and it lacks. Usage is not in it: a runner whose account reaches its reserve pauses its pools instead
(`fact.core.pool_pause`). A runner unseen for `GONE_AFTER` counts as gone. `start_next` starts
a new task only within the free slots the pool's connected runners advertise (`fact.api.capacity`), and
`capacity_hold` says why a pool takes none.
"""

from datetime import datetime, timedelta
from enum import StrEnum
from typing import Literal

from fact.core.runner_settings import RunType
from pydantic import BaseModel, ConfigDict, Field

HEARTBEAT_S = 30.0  # how often a runner advertises its slots
GONE_AFTER = timedelta(minutes=2)  # a runner unseen this long counts as gone

SignIn = Literal["subscription", "api key", "missing"]  # how a harness signs in on a machine, for one pool


class ServingState(StrEnum):
    """Why a runner holds a pool whose project it does not run (`fact.worker.serving_holds`)."""

    LOADING = "loading"  # its first load has not ended: progress, no problem
    FAILED = "failed"  # its load failed, the cause in the `hold`; it is tried again
    STOPPED = "stopped"  # its workers ran and stopped, the cause in the `hold`; they are started again


class RunnerSeen(BaseModel):
    """A connected runner of a pool, as its last heartbeat advertised it."""

    model_config = ConfigDict(frozen=True)

    machine_id: str
    slots: int  # the workspaces it holds at most, of any pool
    free: int  # how many it can take now, less the starts given it since its heartbeat
    last_seen: datetime
    hold: str | None = None  # why it advertises no free slot (Docker unavailable on a docker pool)
    # set when the hold is that it does not run the pool's project; None also from a runner that does not say
    serving_state: ServingState | None = None
    type: RunType | None = None  # how it runs the pool, `docker` or `local` (None: a runner that does not say)
    version: str | None = None  # its fact version (`fact.core.version.VERSION`); None from a runner predating it
    runs: list[str] = Field(default_factory=list)  # the ids of the runs holding one of its slots
    harness_sign_ins: dict[str, SignIn] = Field(default_factory=dict)  # by name, each harness the machine runs
    # of the secrets its project's harness values reference, those the machine lacks, by name
    secrets_missing: list[str] = Field(default_factory=list)
    shared: bool = False  # other pools use its slots too: some may be taken by runs not in `runs`
    stopped: bool = False  # it said it stopped (`fact runner stop`)

    def connected(self, now: datetime) -> bool:
        """Whether it is there: seen within `GONE_AFTER`, and not stopped since."""
        return not self.stopped and now - self.last_seen < GONE_AFTER


def not_running_hold(project: str) -> str:
    """Return the `hold` of a runner sending no `serving_state` on which no version of `project` runs, told by its text."""
    return f"it could not get the {project} project running, the runner's log says why"


def free_slots(runners: list[RunnerSeen]) -> int:
    return sum(max(r.free, 0) for r in runners)


def capacity_hold(pool: str, runners: list[RunnerSeen]) -> str:
    """Why the pool's connected runners take no new run; "" when they take one."""
    if not runners:
        return f"no runner of pool {pool} is connected"
    if free_slots(runners) > 0:
        return ""
    if held := [f"runner {r.machine_id}: {r.hold}" for r in runners if r.hold]:
        return f"the runners of pool {pool} have no free slot ({'; '.join(held)})"
    return f"the runners of pool {pool} have no free slot"
