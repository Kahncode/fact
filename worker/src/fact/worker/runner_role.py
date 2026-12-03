"""
`python -m fact.worker --role runner` (`fact runner`): everything that touches a workspace, on one machine.

A runner serves a runner pool (`--pool`; without it, every pool of the factory settings, as the one `fact dev` starts
does). It loads each project version it serves as the control worker does, building its sandbox images (`docker`), and
joins its build id: for each, every workspace activity on its machine's queue `runner-<pool>-<machine id>`, and
`prepare_workspace` on the pool's `runner-<pool>` (`version_workers.py`). A run's later workspace activities name the
machine's queue in their handle, so they stick to the machine that prepared its workspace until teardown. It holds at
most `--slots` workspaces of a pool at once (default: the pool's `max_concurrent_runs`), polls the pool's queue only
while one is free, and frees it at teardown (`slots.py`). It advertises its free slots to the API every 30 s
(`capacity.py`); while it is the newest generation's runner it watches its Claude account's usage and, once a window
reaches its reserve, pauses every pool it serves until the window's reset (`usage_watch.py`). Like
the control worker it loads each project's new `.fact/` versions and drains the old ones, but makes none current and records nothing in its generation: with `--generation`
it starts only once the generation's control worker is through its start, so both serve the same home SHAs. While
its pool's runs are active it keeps Windows awake (`keep_awake.py`). Without Docker it stays up: it holds its `docker`
pools (0 free slots, the reason in its heartbeat), sends one `machine` refusal for itself, runs `docker info` again
each config round and, once it answers, resolves the refusal and loads the pool's projects (`docker_watch.py`).

It holds no GitHub App key: every token its commands need, and the identity its clones commit as, come from the API
for its runs (`run_github.py`). Every call it makes to the API carries its pool token and machine id with `--token`
(`fact.core.runner_auth`), else the factory's credential, and goes to `runner` routes only. With `temporal.jwt` on it
connects to Temporal with a JWT the API issues and replaces it before it expires (`temporal_jwt.py`), over TLS with
`temporal.tls`.
"""

import asyncio
from collections.abc import Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass, replace
from pathlib import Path

import httpx
from fact.core import generations
from fact.core.activity_contract import machine_queue, runner_queue
from fact.core.logging import configure_logging, get_logger
from fact.core.runner_auth import default_machine_id, runner_headers
from fact.core.settings import Settings, get_settings
from fact.worker.capacity import Advertiser
from fact.worker.client import api_http, connect
from fact.worker.config_versions import ConfigVersions
from fact.worker.docker_watch import DockerWatch
from fact.worker.generation import serve, still_newest
from fact.worker.keep_awake import KeepAwake, api_active_runs, watch_active_runs
from fact.worker.loader import factory_sha
from fact.worker.process import HTTP_TIMEOUT_S, runner_who, stop_task, version_ops
from fact.worker.registry import ApiRegistry
from fact.worker.run_github import api_github
from fact.worker.runners import LocalRunner
from fact.worker.slots import Slots
from fact.worker.temporal_jwt import TemporalJwts, keep_fresh
from fact.worker.usage_watch import UsageWatch, bills_api
from fact.worker.version_workers import Machine, VersionWorkers
from temporalio.client import Client

START_POLL_S = 1.0  # how often a generation's runner looks whether its control worker is through its start
SLOTS_SUBDIR = "run/slots"  # `<data_dir>/run/slots/<generation>-<pool>.json`: the workspaces each runner holds


class GenerationGoneError(RuntimeError):
    """The generation was deleted before its control worker started (a failed upgrade): its runner exits too."""


@dataclass(frozen=True)
class RunnerOptions:
    pool: str | None = None  # None: every pool of the factory settings
    slots: int | None = None  # per pool; None: the pool's `max_concurrent_runs`
    machine_id: str | None = None  # None: this host's name


def _held(holds: dict[str, str], pool: str) -> Callable[[], bool]:
    """Whether the pool's slots take no new run: the pool held (Docker unavailable)."""
    return lambda: pool in holds


def machine(settings: Settings, client: Client | None, options: RunnerOptions, generation: str | None) -> Machine:
    """
    Return the runner's machine: its id and its slots on each pool it serves.

    Without `--pool`, every pool but the `github` ones, whose runs each dispatch their own job.
    """
    if options.pool is None:
        pools = [p for p in settings.pools if p.runner_workflow is None]
    else:
        pools = [p for p in settings.pools if p.name == options.pool]
    if not pools:
        msg = f"runner pool {options.pool!r} is not in the factory settings (`pools` in fact.yaml)"
        raise ValueError(msg)
    folder = settings.data_dir / SLOTS_SUBDIR
    owner = generation or "source"
    slots = {
        p.name: Slots(p.name, options.slots or p.max_concurrent_runs, folder / f"{owner}-{p.name}.json", client)
        for p in pools
    }
    return Machine(options.machine_id or default_machine_id(), slots)


async def wait_started(settings: Settings, generation: str) -> None:
    """Return once the generation's control worker is through its start; raise if the generation is deleted first."""
    directory = generations.generations_dir(settings.data_dir)
    while not generations.started(directory, generation):
        if all(g.id != generation for g in generations.all_generations(directory)):
            msg = f"generation {generation} was deleted before its control worker started"
            raise GenerationGoneError(msg)
        await asyncio.sleep(START_POLL_S)


async def _connect(settings: Settings, http: httpx.AsyncClient, stack: AsyncExitStack) -> Client:
    """Connect to Temporal; with `temporal.jwt`, with a JWT from the API, kept fresh until the stack closes."""
    if not settings.temporal.jwt:
        return await connect(settings)
    jwts = TemporalJwts(http, settings.api_url)
    first = await jwts.issue()
    client = await connect(settings, api_key=first.token)
    refreshing = asyncio.get_running_loop().create_task(keep_fresh(client, jwts, first))
    stack.push_async_callback(stop_task, refreshing)
    return client


async def run_runner(generation: str | None = None, options: RunnerOptions | None = None) -> None:
    options = options or RunnerOptions()
    settings = get_settings()
    configure_logging(settings.env)
    log = get_logger("fact.worker")
    if settings.pool_token is not None and options.pool is None:  # its token reaches its own pool only
        msg = "a runner joining with a pool token serves that token's pool: name it with --pool"
        raise ValueError(msg)
    if generation is not None:
        await wait_started(settings, generation)
    machine_id = options.machine_id or default_machine_id()
    headers = runner_headers(settings, machine_id)  # its pool token with `--token`, else the factory's credential
    async with api_http(settings, HTTP_TIMEOUT_S, headers) as http, AsyncExitStack() as stack:
        client = await _connect(settings, http, stack)
        machine_ = machine(settings, client, options, generation)
        # None: the API has no GitHub App
        run_github = await api_github(http, settings.api_url, settings.github_api_url)
        local = LocalRunner(settings, github=run_github)
        holds: dict[str, str] = {}  # a pool held, and why: Docker unavailable on a `docker` pool
        for pool, slots in machine_.slots.items():
            slots.on_hold = _held(holds, pool)  # it polls for no new run meanwhile
        # until the runner knows its generation it reads and writes nothing; then only as the newest one
        usage = UsageWatch(
            http,
            settings.api_url,
            machine_.id,
            list(machine_.slots),
            settings.claude,
            newest=lambda: False,
            enabled=not bills_api(),  # an API key bills the API: no subscription window to watch
        )
        advertiser = Advertiser(http, settings.api_url, machine_.id, machine_.slots, usage, holds=holds)
        machine_ = replace(machine_, on_usage=advertiser.after_step)
        advertising = asyncio.get_running_loop().create_task(advertiser.run())
        stack.push_async_callback(stop_task, advertising)
        docker = [p for p in machine_.slots if (found := settings.pool(p)) is not None and found.type == "docker"]
        docker_watch = DockerWatch(http, settings.api_url, runner_who(machine_), docker, holds, cwd=Path.cwd())
        await docker_watch.check()  # before loading: without Docker it holds and refuses once, and the rounds load later
        registry = ApiRegistry(http, settings.api_url, runner=True)
        refs = await registry.projects()
        served = await serve(settings, local, generation, refs, records=False)
        usage.newest = lambda: still_newest(settings, served)  # a draining generation neither reads nor writes
        workers = VersionWorkers(client, settings, http, local, None, machine_, run_github=run_github)
        ops = version_ops(workers, served, await factory_sha(), registry, before_round=docker_watch.check)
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
