"""
`python -m fact.worker --role runner` (`fact runner`): everything that touches a workspace, on one machine.

A runner hosts its pools' projects (`docs/spec/project-isolation.md`, Project isolation): for each project of the pools
it serves (`GET /api/v1/runner/projects`), it loads the project from its home at a pinned SHA, checks
it with `fact.sdk.check` and serves its workflows on `wf-<project>` and its control activities on the project's
`control` queue, in the project's namespace, on the credentials of the run each acts for (`run_scoped`,
`fact.worker.run_scope`: run tokens asked with its pool tokens, GitHub tokens through the API). The newest generation's
runner makes those versions current (releasing the routing holds an older version answered), records them in its
generation, and follows each project's `.fact/` changes with the config rounds (`config_versions.py`), loading the new
version beside the old and draining the old one; a project served by several runners has them all poll, and Temporal
gives each task to one. It holds no GitHub App key and no service token: its settings and environment are checked at its
start (`fact.core.runner_auth.factory_secrets_held`), and it refuses to start with any.

A runner serves one or more runner pools, each keyed `<project>/<pool>` with its own pool token:
exactly those of `runner.pools` and `--pool`, each run as its entry says (`runner_pools.py`). With none it waits for one
to be joined to its runner home, or exits saying so without a home. A pool whose token is revoked leaves its home
(`revoked_pools.py`). It builds each version's sandbox images (`docker`), and again in the background once one is a week old
(`sandbox_refresh.py`), and joins its build id: for each, every workspace activity on
its machine's queue
`runner-<project>.<pool>-<machine id>`, and `prepare_workspace` on the pool's `runner-<project>.<pool>`
(`version_workers.py`). A run's later workspace activities name the machine's queue in their handle, so they stick to
the machine that prepared its workspace until teardown. It holds at most its machine's slots of workspaces at once
(`--slots`, else `runner.slots`, else 1), whatever pools they are of, polls the pools' queues only while one is free,
the pool with the fewest workspaces first, and frees it at teardown (`machine_slots.py`, `slots.py`). It advertises its free slots to the API every 30 s
(`capacity.py`); it watches its Claude account's usage from its agent steps (a draining generation's too; only the
newest generation's reads the usage endpoint) and, once a window reaches its reserve, pauses every pool it serves until
the window's reset (`usage_watch.py`). With `--generation` it records the home SHAs it loads, and
marks the generation started once it serves them. While
its pool's runs are active it keeps Windows awake (`keep_awake.py`). It holds a pool while
its project's workflows do not run here (`serving_holds.py`). Without Docker it stays up: it holds its `docker`
pools (0 free slots, the reason in its heartbeat), sends one `machine` refusal for itself, checks Docker again
every `worker.config_poll_seconds` and, once a container starts, resolves the refusal (`docker_watch.py`). At its
start it removes the session folders of chats whose run ended, and it stops its pools' shared light containers once
idle (`light_sessions.py`).

It serves fact's built-in workflows for each of those projects whose `.fact/project.yaml` reads, apart from its own
versions, so a refused `.fact/` leaves them served (`builtin_versions.py`). It reads its settings again within a second of a change to its home (`runner_config.keep_reading`): a pool `join`
added is served, with its token on every call, advertised and its project loaded at once (its heartbeat and config
round woken), and one `leave` removed is served no more (`runner_pools.py`), with no restart; slots, limits, type and usage reserves too.

Every token its commands need, and the identity its clones commit as, come from the API
for its runs (`run_github.py`). Every call it makes to the API carries the pool token of each pool it serves and its
machine id (`fact.core.runner_auth`), never the factory's own credential, and goes to `runner` routes only. With `temporal.jwt` on it
connects to Temporal with a JWT the API issues and replaces it before it expires (`temporal_jwt.py`), over TLS with
`temporal.tls`.
"""

import asyncio
import os
import time
from collections import ChainMap
from collections.abc import Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass, replace
from pathlib import Path

import httpx
from fact.core import generations
from fact.core.dev_home_files import home_of
from fact.core.logging import configure_logging, get_logger
from fact.core.runner_auth import default_machine_id, runner_headers, serves_a_pool
from fact.core.settings import Settings, config_file, get_settings
from fact.worker.bases import Bases
from fact.worker.builtin_versions import builtin_versions
from fact.worker.capacity import Advertiser, refusal_of, write_record
from fact.worker.client import api_http
from fact.worker.docker_watch import DockerWatch
from fact.worker.error_reports import start_runner_reports
from fact.worker.generation import serve, still_newest
from fact.worker.keep_awake import KeepAwake, api_active_runs, watch_active_runs
from fact.worker.light_sessions import LightSessions, runner_clients
from fact.worker.loader import factory_sha
from fact.worker.machine_generations import MachineGenerations, heartbeat_path
from fact.worker.namespaces import TemporalClients, in_namespaces
from fact.worker.process import HTTP_TIMEOUT_S, run_scoped, runner_who, stop_task
from fact.worker.read_token import api_read_token
from fact.worker.registry import ApiRegistry
from fact.worker.revoked_pools import RevokedPools, named_revoked
from fact.worker.run_github import api_github
from fact.worker.runner_config import HomeWatch, Wakes, checked_settings, keep_reading, pools_to_serve
from fact.worker.runner_pools import RunnerPools, pools_problem, wanted
from fact.worker.runner_rounds import config_rounds
from fact.worker.runner_start import connect_runner, log_started, make_served_current, refuse_now
from fact.worker.runners import LocalRunner
from fact.worker.sandbox_refresh import refresh_served
from fact.worker.secrets import runner_secrets
from fact.worker.serving_holds import holds_of, replaces_older, serving_of
from fact.worker.usage_watch import UsageWatch, bills_api
from fact.worker.version_workers import Machine, VersionWorkers

logger = get_logger(__name__)


@dataclass(frozen=True)
class RunnerOptions:
    pools: tuple[str, ...] = ()  # `<project>/<pool>` each, beside `runner.pools`
    slots: int | None = None  # the machine's; None: `runner.slots`, else 1
    machine_id: str | None = None  # None: this host's name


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
        on_hold=lambda pool: pool in holds,
    )
    pools.start()
    return pools


async def run_runner(generation: str | None = None, options: RunnerOptions | None = None) -> None:
    """
    Serve the runner's pools until canceled.

    One with no pool to serve at its start, its last one left or revoked (the API says so at its first call), waits
    for one to be joined, and counts as started: it holds up no upgrade.
    """
    options = options or RunnerOptions()
    configure_logging(get_settings().env)
    settings_class = type(get_settings())
    revoked = RevokedPools(lambda: home_of(settings_class()))

    def read() -> Settings:
        return revoked.unrevoked(settings_class())

    def idle() -> None:
        if generation is not None:
            generations.mark_started(generations.generations_dir(get_settings().data_dir), generation)

    while True:
        watch = HomeWatch(config_file().parent, time.monotonic())  # before the read: no later change is missed
        named = await pools_to_serve(read, lambda s: pools_problem(s, options.pools), watch, idle=idle)
        settings = checked_settings(named, os.environ)
        try:
            await _serve_pools(settings, generation, options, revoked=revoked, read=read, watch=watch)
        except httpx.HTTPStatusError as exc:  # at its start: once it serves, each loop logs its own
            if named_revoked(exc.response):
                continue
            if refused := refusal_of(exc):  # no heartbeat said it: `fact runner status` does
                body = {"pools": [{"pool": pool} for pool in wanted(settings, options.pools)]}
                write_record(heartbeat_path(settings.data_dir, generation), body, ok=False, refused=refused)
            raise
        return


async def _serve_pools(  # noqa: PLR0913
    settings: Settings,
    generation: str | None,
    options: RunnerOptions,
    *,
    revoked: RevokedPools,
    read: Callable[[], Settings],
    watch: HomeWatch,
) -> None:
    # each pool's token, never the factory's credential
    headers = runner_headers(settings, machine_id := options.machine_id or default_machine_id())
    async with api_http(settings, HTTP_TIMEOUT_S, headers, heard=revoked.heard) as http, AsyncExitStack() as stack:

        def serving() -> bool:  # whether it serves a pool now: with none, the API refuses its calls
            return serves_a_pool(http.headers)

        clients, reissue = await connect_runner(settings, http, stack)
        holds: dict[str, str] = {}  # a pool held, and why: Docker unavailable on a `docker` pool (no new run then)
        pools = runner_pools(settings, clients, options, generation=generation, holds=holds)
        machine_ = Machine(machine_id, pools.slots, pools=pools.pools)
        unserved = holds_of(pools, replaces=replaces_older(settings, generation))
        run_github = await api_github(http, settings.api_url, settings.github_api_url)  # None: the API has no App
        await start_runner_reports(settings, http, stack, run_github)  # fact's own bugs to the factory's Sentry
        local = LocalRunner(settings, github=run_github)
        # it acts on its steps' streams at once; it reads the usage endpoint only once it knows it is the newest
        usage = UsageWatch(
            http,
            settings.api_url,
            machine_.id,
            pools.served,
            lambda: pools.settings,  # as read last
            newest=lambda: False,
            # an API key alone bills the API: no Claude subscription to watch
            watch_claude=not all(bills_api(runner_secrets(pool)) for pool in (None, *pools.served)),
        )
        advertiser = Advertiser(
            http,
            settings.api_url,
            machine_.id,
            machine_.slots,
            usage,
            holds=ChainMap(holds, pools.switching, unserved),  # ty: ignore[invalid-argument-type] - only its first mapping is ever written
            serving_state=lambda pool: None if pool in holds or pool in pools.switching else unserved.state(pool),
            pools=pools.pools,
            harnesses=lambda: pools.settings.runner.harnesses,  # as read last
            record=heartbeat_path(settings.data_dir, generation),
            generations=MachineGenerations(settings.data_dir, generation),  # only the newest advertises the machine
        )
        machine_ = replace(machine_, on_usage=advertiser.after_step)
        stack.push_async_callback(stop_task, asyncio.get_running_loop().create_task(advertiser.run()))
        # the chats' leftover folders swept, then the shared light containers stopped once idle (`light_sessions.py`)
        light = LightSessions(settings, pools, runner_clients(pools))
        stack.push_async_callback(stop_task, asyncio.get_running_loop().create_task(light.run()))
        docker_watch = DockerWatch(http, settings.api_url, runner_who(machine_), pools.docker, holds, cwd=Path.cwd())
        await (
            docker_watch.check()
        )  # before loading: without Docker it holds and refuses once, and the rounds load later
        watching = docker_watch.run(settings.worker.config_poll_seconds)
        stack.push_async_callback(stop_task, asyncio.get_running_loop().create_task(watching))
        refs = await (registry := ApiRegistry(http, settings.api_url, serving)).projects()
        bases = Bases.of(settings, local.remote_url, api_read_token(http, settings.api_url))  # one per process
        served = await in_namespaces(clients, await serve(settings, local, generation, refs, bases=bases))
        await refuse_now(http, settings, served, runner_who(machine_))
        usage.newest = lambda: still_newest(settings, served)  # a draining generation never reads the endpoint
        control = await run_scoped(stack, settings, http, github=run_github is not None)
        workers = VersionWorkers(clients, settings, http, local, machine_, control, run_github=run_github)
        advertiser.scripts_missing, advertiser.secrets_missing = workers.scripts_missing, workers.secrets_missing

        builtins = await builtin_versions(settings, factory := await factory_sha(), workers, served, refs, pools=pools)
        stack.push_async_callback(builtins.aclose)
        versions = config_rounds(workers, served, registry, bases, factory, parts=(pools, builtins))
        # the weekly build of the images it serves, by the newest generation alone (`sandbox_refresh.py`)
        stack.push_async_callback(
            stop_task, asyncio.get_running_loop().create_task(refresh_served(settings, pools, served, versions))
        )
        # it reads its pools again: one joined or left with no restart, advertised and loaded at once
        reading = keep_reading(
            pools,
            http,
            machine_.id,
            read,
            reissue=reissue,
            wakes=Wakes(advertiser.woken, versions.woken),
            watch=watch,
        )
        stack.push_async_callback(stop_task, asyncio.get_running_loop().create_task(reading))
        stack.push_async_callback(versions.aclose)
        await versions.start(served.projects, served.draining, {r.name: r.home for r in refs}, served.refused)
        await make_served_current(clients, served, http, settings)
        await builtins.sync()  # each project's built-in workflows, whether its own load or not
        unserved.started(serving_of(versions, workers), advertiser.woken)
        if generation is not None:  # through its start: `fact dev` keeps it, and stops what no run needs any more
            generations.mark_started(generations.generations_dir(settings.data_dir), generation)
        log_started(settings, generation, machine_, served.projects)
        watcher = asyncio.get_running_loop().create_task(versions.run(settings.worker.config_poll_seconds))
        stack.push_async_callback(stop_task, watcher)  # before the workers stop: no swap half done
        # on this (the event-loop) thread: the keep-awake hold lasts only while its calling thread lives
        keeper = KeepAwake(enabled=settings.worker.keep_awake)
        await watch_active_runs(keeper, api_active_runs(settings.api_url, http, serving))  # until canceled
