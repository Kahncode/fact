"""
A runner's live capacity: the slots it advertises (`docs/spec/project-isolation.md`, Control and runners).

`Advertiser` runs one round every `HEARTBEAT_S`, or at once when woken (`woken`: the runner's settings read again
changed its pools, slots, a pool's type or limits, `runner_config.read_again`): a round of the runner's usage watch (`usage_watch.UsageWatch`, which
pauses the pools it serves once its Claude account reaches its reserve), then the heartbeat (`PUT /runner/heartbeat`):
its machine id, and for each pool it serves how it runs it (`type`), the machine's slots and the free ones (those no
workspace holds, of any pool), whether other pools share them (`shared`: never which), none free while the pool is held
(Docker unavailable on a `docker` pool, `docker_watch.py`; changing its type, `pool_switch.py`; its project's
workflows not running here, `serving_holds.py`), with the reason as its `hold`, the ids of the runs holding its slots (`Slots.held`), its fact version and the names of the secrets the pool's
project's harnesses reference that it lacks (`missing`, never a value). No usage: usage never stops a runner's slots,
it pauses its pools in the factory. After each agent step it
hands the windows the step's stream reported to the watch and advertises at once. An API out of reach is logged.
Each heartbeat is also written to `record` (`<data_dir>/run/heartbeats/<generation>.json`, with when it was sent and
whether the API took it), which `fact runner status` reads. Nothing here is a run's state.
"""

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from fact.core.capacity import HEARTBEAT_S
from fact.core.claude_usage import ClaudeUsage
from fact.core.logging import get_logger
from fact.core.runner_settings import RunnerPool
from fact.core.version import VERSION
from fact.worker.slots import Slots
from fact.worker.usage_watch import Refusal, UsageWatch
from fact.worker.wake import Wake

log = get_logger(__name__)

API_PREFIX = "/api/v1"


class Advertiser:
    """Advertise the runner's free slots on each pool it serves, and run its usage watch."""

    def __init__(  # noqa: PLR0913 - what a heartbeat is made of
        self,
        http: httpx.AsyncClient,
        api_url: str,
        machine_id: str,
        slots: Mapping[str, Slots],
        watch: UsageWatch | None = None,
        *,
        holds: Mapping[str, str] | None = None,
        pools: Mapping[str, RunnerPool] | None = None,
        missing: Mapping[str, list[str]] | None = None,
        record: Path | None = None,
    ) -> None:
        self._http, self._base = http, api_url.rstrip("/") + API_PREFIX
        self._machine_id, self._slots, self._watch = machine_id, slots, watch
        self._holds = holds if holds is not None else {}  # pool to why it takes no run (`docker_watch.DockerWatch`)
        self._pools = pools if pools is not None else {}  # how it runs each pool (`runner_pools.RunnerPools.pools`)
        self._missing = missing if missing is not None else {}  # pool to the secret names it lacks (`Machine`)
        self._record = record  # where the last heartbeat is written, for `fact runner status`
        self.woken = Wake()  # set: the next round runs now (a pool joined, left or changed)

    def heartbeat(self) -> dict[str, Any]:
        """Return the heartbeat's body now: how it runs each pool, its slots, none free while held, and what it holds."""
        pools = [
            {
                "pool": pool,
                "type": settings.type if (settings := self._pools.get(pool)) is not None else None,
                "slots": s.machine.size,
                "shared": len(self._slots) > 1,
                "free": 0 if pool in self._holds else s.open_slots(),
                "hold": self._holds.get(pool),
                "runs": sorted(s.held),
                "version": VERSION,
                "missing_secrets": list(self._missing.get(pool, [])),
            }
            for pool, s in self._slots.items()
        ]
        return {"machine_id": self._machine_id, "pools": pools}

    async def beat(self) -> None:
        body, ok = self.heartbeat(), False
        try:
            response = await self._http.put(self._base + "/runner/heartbeat", json=body)
            response.raise_for_status()
            ok = True
        except httpx.HTTPError as exc:
            log.warning("runner_report_failed", what="heartbeat", error=str(exc))
        self._write(body, ok=ok)

    def _write(self, body: dict[str, Any], *, ok: bool) -> None:
        if self._record is None:
            return
        try:
            self._record.parent.mkdir(parents=True, exist_ok=True)
            sent = {"sent_at": datetime.now(UTC).isoformat(), "ok": ok, **body}
            self._record.write_text(json.dumps(sent), encoding="utf-8")
        except OSError as exc:
            log.warning("runner_heartbeat_unwritten", error=str(exc))

    async def after_step(self, usage: ClaudeUsage, refusal: Refusal | None = None) -> None:
        """After an agent step: give the watch the windows its stream reported and its refusal, and advertise at once."""
        if self._watch is not None:
            await self._watch.observe(usage)
            if refusal is not None:
                await self._watch.refused(refusal)
        await self.beat()

    async def run(self) -> None:
        """Each `HEARTBEAT_S`, or once woken: a round of the usage watch, then advertise, until canceled."""
        while True:
            try:
                if self._watch is not None:
                    await self._watch.round()
                await self.beat()
            except Exception:  # a bug here must not stop the heartbeats: the pool would lose this runner
                log.exception("runner_heartbeat_failed")
            await self.woken.sleep(HEARTBEAT_S)
