"""
A runner's settings (`fact.worker.runner_role`): checked at its start, and read again as soon as the home changes.

A runner holds no GitHub App key and no service token: `checked_settings` refuses to start with any
(`fact.core.runner_auth.factory_secrets_held`). `read_again` serves the pools its settings name now: a pool
`fact runner join` added to the runner home is served from then on, with its token on every call, and one `leave`
removed is served no more (`runner_pools.py`), without a restart. `keep_reading` looks at the modification times of the
home's `fact.yaml`, `fact.local.yaml` (a checkout's, under `fact dev`), `.env` and `pools/*.env` every `LOOK_S` (stats alone: nothing is read while they stay the same)
and reads the settings again once one changed, a file added or removed included, and every `READ_AGAIN_S` whatever
they say. A read that changed the runner's settings, or its accounts' usage reserves, wakes its heartbeat and the usage
watch that runs with it (`capacity.Advertiser`), and one that added a
pool its config round too (`config_versions.ConfigVersions`): a pool joined is advertised and its project loaded within
seconds, not at their next interval.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import httpx
from fact.core.logging import get_logger
from fact.core.runner_auth import (
    MACHINE_HEADER,
    POOL_TOKENS_HEADER,
    factory_secrets_held,
    runner_headers,
    token_problem,
    without_factory_secrets,
)
from fact.core.runner_home import POOLS_DIR
from fact.core.settings import Settings, config_file, reads_runner_home
from fact.worker.runner_pools import RunnerPools
from fact.worker.wake import Wake

logger = get_logger(__name__)
READ_AGAIN_S = 60.0  # how often the runner reads its settings again whatever their files' times say
LOOK_S = 1.0  # how often it looks at their files' times: a pool joined or left is taken within about a second


CREDENTIAL_HEADERS = ("Authorization", POOL_TOKENS_HEADER, MACHINE_HEADER)
SETTINGS_FILES = ("fact.yaml", "fact.local.yaml", ".env")

type Reissue = Callable[[], Awaitable[None]]
type Stamp = dict[str, tuple[int, int]]  # each home file present, by name, to its modification time and size


@dataclass(frozen=True)
class Wakes:
    """The loops a read that changed the runner's settings wakes: its heartbeat; its config round for a pool added."""

    heartbeat: Wake | None = None
    config: Wake | None = None


def home_stamp(home: Path) -> Stamp:
    """Return the modification time and size of the home's settings files and `pools/*.env`, those present."""
    stamp: Stamp = {}
    for path in [*(home / name for name in SETTINGS_FILES), *(home / POOLS_DIR).glob("*.env")]:
        try:
            info = path.stat()
        except OSError:  # absent (or gone meanwhile): its absence is the stamp
            continue
        stamp[path.relative_to(home).as_posix()] = (info.st_mtime_ns, info.st_size)
    return stamp


class HomeWatch:
    """Whether the runner reads its settings again now: a home file changed, or `READ_AGAIN_S` passed since the last."""

    def __init__(self, home: Path, now: float, *, interval_s: float = READ_AGAIN_S) -> None:
        self._home, self._interval_s = home, interval_s
        self._stamp, self._read_at = home_stamp(home), now

    def due(self, now: float) -> bool:
        """Return whether to read now; when it does, the files' times and `now` are those of this read."""
        stamp = home_stamp(self._home)
        if stamp == self._stamp and now - self._read_at < self._interval_s:
            return False
        self._stamp, self._read_at = stamp, now
        return True


def set_credential(http: httpx.AsyncClient, settings: Settings, machine_id: str) -> None:
    """Make every later call of `http` carry `settings`' pool tokens (`runner_headers`), and no token it dropped."""
    for header in CREDENTIAL_HEADERS:
        http.headers.pop(header, None)
    http.headers.update(runner_headers(settings, machine_id))


async def read_again(  # noqa: PLR0913 - the runner's pools, credential and the loops it wakes
    pools: RunnerPools,
    http: httpx.AsyncClient,
    machine_id: str,
    read: Callable[[], Settings],
    *,
    reissue: Reissue | None = None,
    wakes: Wakes | None = None,
) -> bool:
    """
    Read the runner's settings again and serve the pools they name now; return whether the pools changed.

    A pool joined: its token on every call from now on, then served (`RunnerPools.reread`); a pool left: no longer
    served, its token no longer sent. Settings that do not read (a hand edit with a mistake) change nothing. A change
    (pools, slots, a pool's type or limits, a usage reserve) wakes `wakes.heartbeat`; a pool added, `wakes.config` too.
    """
    try:
        fresh = read()
    except ValueError as exc:  # pydantic's ValidationError: a hand edit that does not validate
        logger.warning("runner_settings_unread", error=str(exc))
        return False
    if problem := token_problem(fresh):
        logger.warning("runner_settings_unread", error=problem)
        return False
    headers = runner_headers(fresh, machine_id)
    # against what it sends: the settings it had read their tokens from `.env` now, so a token replaced there is no change
    same_credential = all(http.headers.get(name) == headers.get(name) for name in CREDENTIAL_HEADERS)
    held = pools.settings
    same = (fresh.runner, fresh.claude, fresh.codex) == (held.runner, held.claude, held.codex)
    if same and same_credential:
        return False
    set_credential(http, fresh, machine_id)
    added, left = pools.reread(fresh)
    if (added or left) and pools.served and reissue is not None:
        await reissue()
    wakes = wakes or Wakes()
    if wakes.heartbeat is not None:
        wakes.heartbeat.set()
    if added and wakes.config is not None:
        wakes.config.set()
    return bool(added or left)


async def pools_to_serve(  # noqa: PLR0913 - what it reads, and the clock tests control
    read: Callable[[], Settings],
    problem: Callable[[Settings], str],
    watch: HomeWatch,
    *,
    idle: Callable[[], None],
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> Settings:
    """
    Return the runner's settings once they name a pool it can serve; `ValueError` when no home could name one later.

    A runner started on a home with no pool, its last one left or revoked, waits here for `fact runner join`, calling
    nothing; `idle` is called first. `problem` says why the settings cannot be served ("" when they can).
    """
    settings = read()
    if (why := problem(settings)) and (settings.runner.pools or not reads_runner_home()):
        raise ValueError(why)
    if why:
        idle()
        logger.info("runner_idle", reason="no pool is joined: waiting for `fact runner join`")
    while why:
        await sleep(LOOK_S)
        if watch.due(clock()):
            try:
                settings = read()
            except ValueError as exc:  # a hand edit that does not validate
                logger.warning("runner_settings_unread", error=str(exc))
                continue
            why = problem(settings)
    return settings


async def keep_reading(  # noqa: PLR0913
    pools: RunnerPools,
    http: httpx.AsyncClient,
    machine_id: str,
    read: Callable[[], Settings],
    *,
    reissue: Reissue | None = None,
    wakes: Wakes | None = None,
    watch: HomeWatch | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> None:
    """
    `read_again` once a settings file changed, or `READ_AGAIN_S` passed, until canceled.

    `watch` is the one made before the settings were first read (default: from now): the runner loads its projects
    in between, for minutes at times, and a pool joined meanwhile is then read at the first look.
    """
    watch = watch or HomeWatch(config_file().parent, clock())
    while True:
        await sleep(LOOK_S)
        if not watch.due(clock()):
            continue
        try:
            await read_again(pools, http, machine_id, read, reissue=reissue, wakes=wakes)
        except Exception:  # a bug here must not stop the runner: it serves the pools it has
            logger.exception("runner_settings_read_failed")


def checked_settings(settings: Settings, environ: Mapping[str, str]) -> Settings:
    """
    Return the runner's settings once they and its environment hold none of the factory's secrets; raise otherwise.

    The App key's path alone is dropped (`fact.core.runner_auth.without_factory_secrets`): `fact dev`'s runner reads
    the checkout's `.env`, which names it for the factory's own processes.
    """
    if held := factory_secrets_held(settings, environ):
        msg = (
            f"a runner holds no GitHub App key and no service token, but {', '.join(held)} is set: remove it from "
            "the runner's settings and environment (it runs its projects' workflow code)"
        )
        raise ValueError(msg)
    return without_factory_secrets(settings)
