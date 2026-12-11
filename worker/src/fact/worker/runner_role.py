"""
`python -m fact.worker --role runner` (`fact runner`): everything that touches a workspace, on one machine.

A runner serves one or more runner pools, each keyed `<project>/<pool>` with its own pool token and its own slots:
exactly those of `runner.pools` and `--pool`, each run as its entry says (`runner_pools.py`); with none it says so and
exits. It loads each project version it serves as the control worker does, building its
sandbox images (`docker`), and joins its build id: for each, every workspace activity on its machine's queue
`runner-<project>.<pool>-<machine id>`, and `prepare_workspace` on the pool's `runner-<project>.<pool>`
(`version_workers.py`). A run's later workspace activities name the machine's queue in their handle, so they stick to
the machine that prepared its workspace until teardown. It holds at most its slots of a pool's workspaces at once (the
entry's, else `--slots`, else 1), polls the pool's queue only while one is free, and
frees it at teardown (`slots.py`): a full pool never stops another from taking a run. It advertises its free slots to the API every 30 s
(`capacity.py`); it watches its Claude account's usage from its agent steps (a draining generation's too; only the
newest generation's reads the usage endpoint) and, once a window reaches its reserve, pauses every pool it serves until the window's reset (`usage_watch.py`). Like
the control worker it loads each project's new `.fact/` versions and drains the old ones, but makes none current and records nothing in its generation: with `--generation`
it starts only once the generation's control worker is through its start, so both serve the same home SHAs. While
its pool's runs are active it keeps Windows awake (`keep_awake.py`). Without Docker it stays up: it holds its `docker`
pools (0 free slots, the reason in its heartbeat), sends one `machine` refusal for itself, runs `docker info` again
each config round and, once it answers, resolves the refusal and loads the pool's projects (`docker_watch.py`).

It reads its settings again every `READ_AGAIN_S` (`read_again`): a pool `fact runner join` added to the runner
home is served from then on, with its token on every call and its project loaded at the next config round, and one
`leave` removed is served no more (`runner_pools.py`), without a restart.

It holds no GitHub App key: every token its commands need, and the identity its clones commit as, come from the API
for its runs (`run_github.py`). Every call it makes to the API carries the pool token of each pool it serves and its
machine id (`fact.core.runner_auth`), never the factory's own credential, and goes to `runner` routes only. With `temporal.jwt` on it
connects to Temporal with a JWT the API issues and replaces it before it expires (`temporal_jwt.py`), over TLS with
`temporal.tls`.
"""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass, replace
from pathlib import Path

import httpx
from fact.core import generations
from fact.core.activity_contract import machine_queue, runner_queue
from fact.core.logging import configure_logging, get_logger
from fact.core.runner_auth import (
    MACHINE_HEADER,
    NO_POOL,
    POOL_TOKENS_HEADER,
    default_machine_id,
    runner_headers,
    token_problem,
)
from fact.core.runner_home import HEARTBEATS_SUBDIR
from fact.core.settings import Settings, get_settings
from fact.worker.capacity import Advertiser
from fact.worker.client import api_http, connect
from fact.worker.config_versions import ConfigVersions
from fact.worker.docker_watch import DockerWatch
from fact.worker.generation import serve, still_newest
from fact.worker.keep_awake import KeepAwake, api_active_runs, watch_active_runs
from fact.worker.loader import factory_sha
from fact.worker.namespaces import TemporalClients
from fact.worker.process import HTTP_TIMEOUT_S, runner_who, stop_task, version_ops
from fact.worker.registry import ApiRegistry
from fact.worker.run_github import api_github
from fact.worker.runner_pools import RunnerPools, wanted
from fact.worker.runners import LocalRunner
from fact.worker.temporal_jwt import TemporalJwts, keep_fresh
from fact.worker.usage_watch import UsageWatch, bills_api
from fact.worker.version_workers import Machine, VersionWorkers

START_POLL_S = 1.0  # how often a generation's runner looks whether its control worker is through its start
logger = get_logger(__name__)
READ_AGAIN_S = 60.0  # how often the runner reads its settings again: a pool joined or left needs no restart


class GenerationGoneError(RuntimeError):
    """The generation was deleted before its control worker started (a failed upgrade): its runner exits too."""


@dataclass(frozen=True)
class RunnerOptions:
    pools: tuple[str, ...] = ()  # `<project>/<pool>` each, beside `runner.pools`
    slots: int | None = None  # per pool without its own; None: 1
    machine_id: str | None = None  # None: this host's name


def heartbeat_record(settings: Settings, generation: str | None) -> Path:
    """Where this runner process writes its last heartbeat (`capacity.Advertiser`), which `fact runner status` reads."""
    return settings.data_dir / HEARTBEATS_SUBDIR / f"{generation or 'source'}.json"


def _held(holds: dict[str, str]) -> Callable[[str], Callable[[], bool]]:
    """Whether a pool's slots take no new run: the pool held (Docker unavailable)."""
    return lambda pool: lambda: pool in holds


def runner_pools(
    settings: Settings,
    clients: TemporalClients | None,
    options: RunnerOptions,
    *,
    generation: str | None,
    holds: dict[str, str],
) -> RunnerPools:
    """Return the pools the runner serves, with their slots and entries (`runner_pools.py`); `ValueError` for none."""
    pools = RunnerPools(
        settings,
        clients,
        named=options.pools,
        slots=options.slots,
        generation=generation,
        on_hold=_held(holds),
    )
    pools.start()
    return pools


def pools_problem(settings: Settings, named: tuple[str, ...]) -> str:
    """Why the runner cannot start ("" when it can): it serves no pool, or a pool without its token."""
    entries = wanted(settings, named)
    if not entries:
        return NO_POOL
    if missing := [key for key, entry in entries.items() if entry.pool_token() is None]:
        return (
            f"runner pools {', '.join(missing)} have no pool token: a runner has one for each pool it serves "
            "(`--token`, or the variable its entry's `token_env` names)"
        )
    return ""


async def wait_started(settings: Settings, generation: str) -> None:
    """Return once the generation's control worker is through its start; raise if the generation is deleted first."""
    directory = generations.generations_dir(settings.data_dir)
    while not generations.started(directory, generation):
        if all(g.id != generation for g in generations.all_generations(directory)):
            msg = f"generation {generation} was deleted before its control worker started"
            raise GenerationGoneError(msg)
        await asyncio.sleep(START_POLL_S)


type Reissue = Callable[[], Awaitable[None]]


async def _connect(
    settings: Settings, http: httpx.AsyncClient, stack: AsyncExitStack
) -> tuple[TemporalClients, Reissue | None]:
    """
    Connect to Temporal, a client per namespace on one connection (`namespaces.py`); return it and its JWT's reissue.

    With `temporal.jwt`, with a JWT from the API reaching the namespaces of its pools' projects and the factory's, kept
    fresh until the stack closes: set on the connection, each refresh reaches every namespace's client. The reissue
    asks for one at once, after the runner's pools changed, so a pool's project joined is reached without waiting.
    """
    if not settings.temporal.jwt:
        return TemporalClients(await connect(settings), settings.temporal), None
    jwts = TemporalJwts(http, settings.api_url)
    first = await jwts.issue()
    client = await connect(settings, api_key=first.token)
    refreshing = asyncio.get_running_loop().create_task(keep_fresh(client, jwts, first))
    stack.push_async_callback(stop_task, refreshing)

    async def reissue() -> None:
        try:
            client.api_key = (await jwts.issue()).token
        except httpx.HTTPError as exc:  # the refresh loop tries again before the current one expires
            logger.warning("temporal_jwt_reissue_failed", error=str(exc) or type(exc).__name__)

    return TemporalClients(client, settings.temporal), reissue


def set_credential(http: httpx.AsyncClient, settings: Settings, machine_id: str) -> None:
    """Make every later call of `http` carry `settings`' pool tokens (`runner_headers`), and no token it dropped."""
    for header in ("Authorization", POOL_TOKENS_HEADER, MACHINE_HEADER):
        http.headers.pop(header, None)
    http.headers.update(runner_headers(settings, machine_id))


async def read_again(
    pools: RunnerPools,
    http: httpx.AsyncClient,
    machine_id: str,
    read: Callable[[], Settings],
    *,
    reissue: Reissue | None = None,
) -> bool:
    """
    Read the runner's settings again and serve the pools they name now; return whether the pools changed.

    A pool joined: its token on every call from now on, then served (`RunnerPools.reread`); a pool left: no longer
    served, its token no longer sent. Settings that do not read (a hand edit with a mistake) change nothing.
    """
    try:
        fresh = read()
    except ValueError as exc:  # pydantic's ValidationError: a hand edit that does not validate
        logger.warning("runner_settings_unread", error=str(exc))
        return False
    if problem := token_problem(fresh):
        logger.warning("runner_settings_unread", error=problem)
        return False
    before = pools.settings
    if fresh.runner == before.runner and runner_headers(fresh, machine_id) == runner_headers(before, machine_id):
        return False
    set_credential(http, fresh, machine_id)
    added, left = pools.reread(fresh)
    if (added or left) and reissue is not None:
        await reissue()
    return bool(added or left)


async def keep_reading(  # noqa: PLR0913
    pools: RunnerPools,
    http: httpx.AsyncClient,
    machine_id: str,
    read: Callable[[], Settings],
    *,
    reissue: Reissue | None = None,
    interval_s: float = READ_AGAIN_S,
) -> None:
    """`read_again` every `interval_s`, until canceled."""
    while True:
        await asyncio.sleep(interval_s)
        try:
            await read_again(pools, http, machine_id, read, reissue=reissue)
        except Exception:  # a bug here must not stop the runner: it serves the pools it has
            logger.exception("runner_settings_read_failed")


async def run_runner(generation: str | None = None, options: RunnerOptions | None = None) -> None:
    options = options or RunnerOptions()
    settings = get_settings()
    configure_logging(settings.env)
    log = get_logger("fact.worker")
    if problem := pools_problem(settings, options.pools):
        raise ValueError(problem)
    if generation is not None:
        await wait_started(settings, generation)
    machine_id = options.machine_id or default_machine_id()
    headers = runner_headers(settings, machine_id)  # each pool's token, never the factory's credential
    async with api_http(settings, HTTP_TIMEOUT_S, headers) as http, AsyncExitStack() as stack:
        clients, reissue = await _connect(settings, http, stack)
        holds: dict[str, str] = {}  # a pool held, and why: Docker unavailable on a `docker` pool (no new run then)
        pools = runner_pools(settings, clients, options, generation=generation, holds=holds)
        machine_ = Machine(machine_id, pools.slots, pools=pools.pools)
        run_github = await api_github(http, settings.api_url, settings.github_api_url)  # None: the API has no App
        local = LocalRunner(settings, github=run_github)
        # it acts on its steps' streams at once; it reads the usage endpoint only once it knows it is the newest
        usage = UsageWatch(
            http,
            settings.api_url,
            machine_.id,
            pools.served,
            settings.claude,
            newest=lambda: False,
            enabled=not bills_api(),  # an API key bills the API: no subscription window to watch
        )
        advertiser = Advertiser(
            http,
            settings.api_url,
            machine_.id,
            machine_.slots,
            usage,
            holds=holds,
            pools=pools.pools,
            missing=machine_.missing_secrets,
            record=heartbeat_record(settings, generation),
        )
        machine_ = replace(machine_, on_usage=advertiser.after_step)
        advertising = asyncio.get_running_loop().create_task(advertiser.run())
        stack.push_async_callback(stop_task, advertising)
        docker_watch = DockerWatch(http, settings.api_url, runner_who(machine_), pools.docker, holds, cwd=Path.cwd())
        await (
            docker_watch.check()
        )  # before loading: without Docker it holds and refuses once, and the rounds load later
        registry = ApiRegistry(http, settings.api_url, runner=True)
        refs = await registry.projects()
        served = await serve(settings, local, generation, refs, records=False)
        usage.newest = lambda: still_newest(settings, served)  # a draining generation never reads the endpoint
        workers = VersionWorkers(clients, settings, http, local, None, machine_, run_github=run_github)

        ops = version_ops(
            workers,
            served,
            await factory_sha(),
            registry,
            before_round=docker_watch.check,
            settings_now=lambda: pools.settings,
        )
        # it reads its pools again: one joined or left with no restart
        reading = asyncio.get_running_loop().create_task(
            keep_reading(pools, http, machine_.id, type(settings), reissue=reissue)
        )
        stack.push_async_callback(stop_task, reading)
        versions = ConfigVersions(ops, watch=lambda: still_newest(settings, served))
        stack.push_async_callback(versions.aclose)
        await versions.start(served.projects, served.draining, {r.name: r.home for r in refs}, served.refused)
        queues = [q for pool in machine_.slots for q in (runner_queue(pool), machine_queue(pool, machine_.id))]
        log.info(
            "worker_started",
            role="runner",
            generation=generation,
            machine=machine_.id,
            slots={pool: s.size for pool, s in machine_.slots.items()},
            queues=queues,
            address=settings.temporal.address,
        )
        watcher = asyncio.get_running_loop().create_task(versions.run(settings.worker.config_poll_seconds))
        stack.push_async_callback(stop_task, watcher)  # before the workers stop: no swap half done
        # on this (the event-loop) thread: the keep-awake hold lasts only while its calling thread lives
        keeper = KeepAwake(enabled=settings.worker.keep_awake)
        await watch_active_runs(keeper, api_active_runs(settings.api_url, http))  # until canceled
