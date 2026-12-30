"""
A runner's live capacity: the slots it advertises (`docs/spec/project-isolation.md`, Control and runners).

`Advertiser` runs one round every `HEARTBEAT_S`, or at once when woken (`woken`: the runner's settings read again
changed its pools, slots, a pool's type or limits, or a usage reserve, `runner_config.read_again`): a round of the runner's usage watch (`usage_watch.UsageWatch`, which
pauses the pools it serves once its Claude or Codex account reaches its reserve), then the heartbeat (`PUT /runner/heartbeat`):
its machine id, and for each pool it serves how it runs it (`type`), the machine's slots and the free ones (those no
workspace holds, of any pool), whether other pools share them (`shared`: never which), none free while the pool is held
(Docker unavailable on a `docker` pool, `docker_watch.py`; changing its type, `pool_switch.py`; its project's
workflows not running here, `serving_holds.py`, then also its `serving_state`), with the reason as its `hold`, the ids of the runs holding its slots (`Slots.held`), its fact version and how each harness the machine
runs signs in for the pool (`sign_ins_held`, read at each heartbeat, never a value) and the
names of the secrets its project's harness values need and it lacks (`secrets_missing`). No usage: usage never stops a runner's slots,
it pauses its pools in the factory. After each agent step it
hands the windows the step's stream reported to the watch and advertises at once. An API out of reach is logged.
A runner left with no pool sends none. Each heartbeat is also written to `record`
(`<data_dir>/run/heartbeats/<generation>.json`, with when it was sent, whether the API took it, why it refused it, and what the API last answered of the pools' pauses and runs, with when: `answer`), which `fact runner status` reads, with the names of the secrets each pool's `Script` steps
need and the machine lacks (`script_secrets_missing`, in that file alone). Nothing here is a run's state.

Of the worker generations alive on one machine, only one advertises (`machine_generations.py`): an older one sends no
heartbeat and removes its record once a newer one's is fresh, on its rounds and after its agent steps alike, so its
slots, holds and runs never overwrite the newer one's. The one advertising counts the slots the others hold, and lists
their runs under their pools.
"""

import json
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path
from typing import Any

import httpx
from fact.core.api_paths import api_path
from fact.core.atomic_files import write_whole
from fact.core.capacity import HEARTBEAT_S, ServingState
from fact.core.logging import get_logger
from fact.core.pools import pool_slug
from fact.core.runner_settings import RunnerPool
from fact.core.subscription_usage import SubscriptionUsage
from fact.core.version import VERSION
from fact.worker.machine_generations import MachineGenerations
from fact.worker.secrets import sign_ins_held
from fact.worker.slots import Slots
from fact.worker.usage_watch import Refusal, UsageWatch
from fact.worker.wake import Wake

log = get_logger(__name__)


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
        serving_state: Callable[[str], ServingState | None] = lambda _pool: None,
        pools: Mapping[str, RunnerPool] | None = None,
        harnesses: Callable[[], Sequence[str] | None] = lambda: None,
        record: Path | None = None,
        generations: MachineGenerations | None = None,
    ) -> None:
        self._http, self._base = http, api_path(api_url)
        self._machine_id, self._slots, self._watch = machine_id, slots, watch
        self._holds = holds if holds is not None else {}  # pool to why it takes no run (`docker_watch.DockerWatch`)
        self._serving_state = serving_state  # set for a pool held because its project does not run (`serving_holds`)
        self._pools = pools if pools is not None else {}  # how it runs each pool (`runner_pools.RunnerPools.pools`)
        self._harnesses = harnesses  # those the machine runs now (`RunnerSettings.harnesses`)
        self._record = record  # where the last heartbeat is written, for `fact runner status`
        self._generations = generations  # the machine's other generations: None, it is alone
        self._standing_down = False  # a newer generation advertises the machine
        # the secrets a pool's `Script` steps lack, by name (`VersionWorkers.scripts_missing`), once versions run here
        self.scripts_missing: Callable[[str], Sequence[str]] = lambda _pool: ()
        # those its project's harness values need and the pool lacks (`VersionWorkers.secrets_missing`), sent in the heartbeat
        self.secrets_missing: Callable[[str], Sequence[str]] = lambda _pool: ()
        self.woken = Wake()  # set: the next round runs now (a pool joined, left or changed)

    def heartbeat(self) -> dict[str, Any]:
        """
        Return the heartbeat's body now: how it runs each pool, its slots, none free while held, and what it holds.

        The slots and runs are the machine's: the runs older generations still hold count with its own.
        """
        elsewhere = self._generations.held_elsewhere() if self._generations is not None else {}
        pools = [
            {
                "pool": pool,
                "type": settings.type if (settings := self._pools.get(pool)) is not None else None,
                "slots": s.machine.size,
                "shared": len(self._slots) > 1,
                "free": 0 if pool in self._holds else _open_slots(s, elsewhere),
                "hold": self._holds.get(pool),
                "serving_state": self._serving_state(pool),
                "runs": sorted({*s.held, *elsewhere.get(pool_slug(pool), ())}),
                "version": VERSION,
                "harness_sign_ins": sign_ins_held(self._harnesses(), pool),
                "secrets_missing": list(self.secrets_missing(pool)),
            }
            for pool, s in self._slots.items()
        ]
        return {"machine_id": self._machine_id, "pools": pools}

    def _advertises(self) -> bool:
        """Whether it advertises the machine now; when a newer generation does, its own record goes."""
        advertises = self._generations is None or self._generations.advertises()
        if advertises == self._standing_down:
            self._standing_down = not advertises
            log.info("runner_heartbeat_handover", advertises=advertises)
        if not advertises and self._record is not None:
            self._record.unlink(missing_ok=True)
        return advertises

    async def beat(self) -> None:
        if not self._advertises():
            return
        if not self._slots:  # its last pool left, or was revoked: nothing to advertise until one is joined
            if self._record is not None:
                self._record.unlink(missing_ok=True)
            return
        body, ok, refused, standings = self.heartbeat(), False, None, None
        try:
            response = await self._http.put(self._base + "/runner/heartbeat", json=body)
            response.raise_for_status()
            ok, standings = True, _standings(response)
        except httpx.HTTPError as exc:
            log.warning("runner_report_failed", what="heartbeat", error=str(exc))
            refused = refusal_of(exc)
        self._write(body, ok=ok, refused=refused, standings=standings)

    def _write(
        self, body: dict[str, Any], *, ok: bool, refused: str | None, standings: list[dict[str, Any]] | None
    ) -> None:
        if self._record is None:
            return
        pools = [
            {**p, "script_secrets_missing": list(lacking)} if (lacking := self.scripts_missing(p["pool"])) else p
            for p in body["pools"]
        ]
        write_record(self._record, {**body, "pools": pools}, ok=ok, refused=refused, standings=standings)

    async def after_step(self, usage: SubscriptionUsage, refusal: Refusal | None = None) -> None:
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


def refusal_of(exc: httpx.HTTPError) -> str | None:
    """Return the API's refusal of the runner's credential (401, 403), as it said it; None for any other failure."""
    if not isinstance(exc, httpx.HTTPStatusError):
        return None
    response = exc.response
    if response.status_code not in {HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN}:
        return None
    try:
        detail = response.json()["detail"]
    except ValueError, KeyError, TypeError:
        detail = response.reason_phrase
    return f"{response.status_code}, {detail}"


def _standings(response: httpx.Response) -> list[dict[str, Any]] | None:
    """Return what the API's answer says of each pool, its pause and its runs; None from an API that says nothing."""
    try:
        return response.json()["pools"]
    except ValueError, KeyError, TypeError:
        return None


def _last_answer(record: Path) -> dict[str, Any] | None:
    """Return the answer `record` holds: on disk, so a runner started again while the API is away still has it."""
    try:
        return json.loads(record.read_text(encoding="utf-8")).get("answer")
    except OSError, ValueError, AttributeError:
        return None


def write_record(
    record: Path,
    body: dict[str, Any],
    *,
    ok: bool,
    refused: str | None = None,
    standings: list[dict[str, Any]] | None = None,
) -> None:
    """
    Write a heartbeat's `body` where `fact runner status` reads it: whether the API took it, or why it refused it.

    `standings`: what the API answered of the pools, kept with its time until the API answers again.
    """
    at = datetime.now(UTC).isoformat()
    answer = {"at": at, "pools": standings} if standings is not None else None if ok else _last_answer(record)
    sent = {"sent_at": at, "ok": ok, "refused": refused, "answer": answer, **body}
    try:
        write_whole(record, json.dumps(sent))
    except OSError as exc:
        log.warning("runner_heartbeat_unwritten", error=str(exc))


def _open_slots(slots: Slots, elsewhere: Mapping[str, set[str]]) -> int:
    """Return the machine's slots no workspace holds: of any pool, its own generation's or another's."""
    own = {run_id for pool in slots.machine.pools for run_id in pool.held}
    others = {run_id for runs in elsewhere.values() for run_id in runs} - own
    return max(slots.open_slots() - len(others), 0)
