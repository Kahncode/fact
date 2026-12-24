"""
The chats' sandboxes on a runner (`fact.core.light_sandbox`): what a start removes, and the shared containers it stops.

`docs/spec/planning-sessions.md`, Light sessions share a sandbox per pool, and nothing waits on disk. A run's teardown
ends its session and deletes its folder; what a crash left is removed by the next runner that starts
(`LightSessions.sweep`): every chat's session folder whose run ended, on this machine (`<workspaces_dir>/<run_id>`
holding `SESSION_MARKER`) and in the shared light containers of the `docker` pools it serves. A run has ended unless a
runner of this machine holds its slot (any generation's slots file, `<data_dir>/run/slots/`) and Temporal says its
workflow is still running: a run claims its slot before it makes its folder and frees it only after its teardown. Then,
every `IDLE_CHECK_S`, it stops each of those containers that holds no session and that no session used for
`interactive.idle_stop` (`docker_light.stop_idle`); the next session starts it again.
"""

import asyncio
import json
import shutil
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from fact.core.light_sandbox import SESSION_MARKER
from fact.core.live_sessions import end_all
from fact.core.logging import get_logger
from fact.core.runner_home import SLOTS_SUBDIR
from fact.core.settings import Settings
from fact.worker.runner_pools import RunnerPools
from fact.worker.runners import docker_light
from fact.worker.runners.base import RunnerError
from fact.worker.runners.workspace_files import is_run_id, make_writable_and_retry, run_lock
from fact.worker.slots import workflow_closed
from temporalio.client import Client

log = get_logger(__name__)

IDLE_CHECK_S = 60.0  # how often the runner looks for shared light containers to stop


def held_runs(settings: Settings) -> dict[str, str]:
    """Return every run a runner of this machine holds a slot for (run id to workflow id), from every slots file."""
    held: dict[str, str] = {}
    for path in sorted((settings.data_dir / SLOTS_SUBDIR).glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.warning("slots_unreadable", path=str(path), error=str(exc))
            continue
        if isinstance(data, dict):
            held.update({str(k): str(v) for k, v in data.items()})
    return held


class RunEnds:
    """Whether a run has ended: no slot of this machine holds it, or its workflow is closed in Temporal."""

    def __init__(self, held: Mapping[str, str], clients: Sequence[Client]) -> None:
        self._held, self._clients = held, clients

    async def __call__(self, run_id: str) -> bool:
        workflow_id = self._held.get(run_id)
        if workflow_id is None:
            return True
        return bool(self._clients) and await workflow_closed(self._clients, workflow_id)


def _remove(root: Path) -> list[int]:
    ended = end_all(root)  # a live agent outlives the runner that crashed (`fact.core.live_sessions`)
    shutil.rmtree(root, onexc=make_writable_and_retry)
    return ended


class LightSessions:
    """The sweep at a runner's start and the idle stop of the shared light containers of the pools it serves."""

    def __init__(
        self,
        settings: Settings,
        pools: RunnerPools,
        clients: Sequence[Client],
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._settings, self._pools, self._clients, self._clock = settings, pools, clients, clock

    async def sweep(self) -> list[str]:
        """Remove the session folders of ended runs, here and in the shared containers; return their run ids."""
        workspaces = self._settings.workspaces_dir
        folders = [p for p in workspaces.iterdir() if is_run_id(p.name)] if workspaces.is_dir() else []
        chats = [p for p in folders if (p / SESSION_MARKER).is_file()]  # listed before the slots are read
        ended = RunEnds(held_runs(self._settings), self._clients)
        removed: list[str] = []
        for root in chats:
            if not await ended(root.name):
                continue
            async with run_lock(root):
                pids = await asyncio.to_thread(_remove, root)
            log.info("light_session_swept", run_id=root.name, pids=pids)
            removed.append(root.name)
        if self._pools.docker:
            try:
                removed += await docker_light.sweep(workspaces, list(self._pools.docker), ended)
            except RunnerError as exc:  # Docker down: the next start sweeps
                log.warning("light_sweep_failed", error=str(exc))
        return removed

    async def stop_idle(self) -> list[str]:
        """Stop the shared light containers of the `docker` pools served that no session used for `idle_stop`."""
        if not self._pools.docker:
            return []
        idle = self._settings.interactive.idle_stop.total_seconds()
        return await docker_light.stop_idle(
            self._settings.workspaces_dir, list(self._pools.docker), idle, self._clock()
        )

    async def run(self) -> None:
        """Sweep once, then stop idle containers every `IDLE_CHECK_S`, until canceled."""
        await self.sweep()
        while True:
            await asyncio.sleep(IDLE_CHECK_S)
            try:
                await self.stop_idle()
            except RunnerError as exc:
                log.warning("light_idle_stop_failed", error=str(exc))


def runner_clients(pools: RunnerPools) -> list[Client]:
    """Return every namespace the runs of the pools served live in, once each."""
    found: list[Client] = []
    for key in pools.served:
        found += [c for c in pools.namespaces(key) if all(c is not f for f in found)]
    return found
