"""
`python -m fact.worker --role runner` (`fact runner`): everything that touches a workspace, on one machine.

A runner hosts its pools' projects (`docs/spec/project-isolation.md`, Project isolation): for each project of the pools
it serves (`GET /api/v1/runner/projects`) but the factory's, it loads the project from its home at a pinned SHA, checks
it with `fact.sdk.check` and serves its workflows on `wf-<project>` and its control activities on the project's
`control` queue, in the project's namespace, on the credentials of the run each acts for (`run_scoped`,
`fact.worker.run_scope`: run tokens asked with its pool tokens, GitHub tokens through the API). The newest generation's
runner makes those versions current (releasing the routing holds an older version answered), records them in its
generation, and follows each project's `.fact/` changes with the config rounds (`config_versions.py`), loading the new
version beside the old and draining the old one; a project served by several runners has them all poll, and Temporal
gives each task to one. It holds no GitHub App key and no service token: its settings and environment are checked at its
start (`fact.core.runner_auth.factory_secrets_held`), and it refuses to start with any.

A runner serves one or more runner pools, each keyed `<project>/<pool>` with its own pool token:
exactly those of `runner.pools` and `--pool`, each run as its entry says (`runner_pools.py`); with none it says so and
exits. It builds each version's sandbox images (`docker`), and again in the background once one is a week old
(`sandbox_refresh.py`), and joins its build id: for each, every workspace activity on
its machine's queue
`runner-<project>.<pool>-<machine id>`, and `prepare_workspace` on the pool's `runner-<project>.<pool>`
(`version_workers.py`). A run's later workspace activities name the machine's queue in their handle, so they stick to
the machine that prepared its workspace until teardown. It holds at most its machine's slots of workspaces at once
(`--slots`, else `runner.slots`, else 1), whatever pools they are of, polls the pools' queues only while one is free,
the pool with the fewest workspaces first, and frees it at teardown (`machine_slots.py`, `slots.py`). It advertises its free slots to the API every 30 s
(`capacity.py`); it watches its Claude account's usage from its agent steps (a draining generation's too; only the
newest generation's reads the usage endpoint) and, once a window reaches its reserve, pauses every pool it serves until
the window's reset (`usage_watch.py`). With `--generation` it starts only once the generation's control worker is
through its start, then records the home SHAs it loads. While
its pool's runs are active it keeps Windows awake (`keep_awake.py`). It holds a pool while
its project's workflows do not run here (`serving_holds.py`). Without Docker it stays up: it holds its `docker`
pools (0 free slots, the reason in its heartbeat), sends one `machine` refusal for itself, runs `docker info` again
each config round and, once it answers, resolves the refusal and loads the pool's projects (`docker_watch.py`). At its
start it removes the session folders of chats whose run ended, and it stops its pools' shared light containers once
idle (`light_sessions.py`).

It serves fact's built-in workflows for each of those projects whose `.fact/project.yaml` reads, apart from its own
versions, so a refused `.fact/` leaves them served (`builtin_versions.py`). It reads its settings again within a second of a change to its home (`runner_config.keep_reading`): a pool `join`
added is served, with its token on every call, advertised and its project loaded at once (its heartbeat and config
round woken), and one `leave` removed is served no more (`runner_pools.py`), with no restart; slots, limits, type too.

Every token its commands need, and the identity its clones commit as, come from the API
for its runs (`run_github.py`). Every call it makes to the API carries the pool token of each pool it serves and its
machine id (`fact.core.runner_auth`), never the factory's own credential, and goes to `runner` routes only. With `temporal.jwt` on it
connects to Temporal with a JWT the API issues and replaces it before it expires (`temporal_jwt.py`), over TLS with
`temporal.tls`.
"""

import asyncio
import os
from collections import ChainMap
from contextlib import AsyncExitStack
from dataclasses import dataclass, replace
from pathlib import Path

import httpx
from fact.core import generations
from fact.core.activity_contract import machine_queue, runner_queue
from fact.core.factory_project import is_factory
from fact.core.logging import configure_logging, get_logger
from fact.core.pools import pool_owner
from fact.core.refusals import RefusalClass
from fact.core.runner_auth import default_machine_id, runner_headers
from fact.core.settings import Settings, get_settings
from fact.worker.base_token import api_base_token
from fact.worker.bases import Bases
from fact.worker.builtin_versions import builtin_versions
from fact.worker.capacity import Advertiser
from fact.worker.client import api_http, connect
from fact.worker.docker_watch import DockerWatch
from fact.worker.error_reports import start_runner_reports
from fact.worker.generation import Served, make_current, serve, still_newest
from fact.worker.keep_awake import KeepAwake, api_active_runs, watch_active_runs
from fact.worker.light_sessions import LightSessions, runner_clients
from fact.worker.loader import ProjectWorkflows, factory_sha
from fact.worker.machine_generations import MachineGenerations, heartbeat_path
from fact.worker.namespaces import TemporalClients, in_namespaces
from fact.worker.process import HTTP_TIMEOUT_S, run_scoped, runner_who, stop_task
from fact.worker.refusals import Who, notify_refused, resolve_refusals
from fact.worker.registry import ApiRegistry
from fact.worker.route_holds import release_route_holds
from fact.worker.run_github import api_github
from fact.worker.runner_config import Reissue, Wakes, checked_settings, keep_reading
from fact.worker.runner_pools import RunnerPools, pools_problem
from fact.worker.runner_rounds import config_rounds
from fact.worker.runners import LocalRunner
from fact.worker.sandbox_refresh import refresh_served
from fact.worker.secrets import runner_secrets
from fact.worker.serving_holds import ServingHolds, replaces_older
from fact.worker.temporal_jwt import TemporalJwts, keep_fresh
from fact.worker.usage_watch import UsageWatch, bills_api
from fact.worker.version_workers import Machine, VersionWorkers

START_POLL_S = 1.0  # how often a generation's runner looks whether its control worker is through its start
logger = get_logger(__name__)


class GenerationGoneError(RuntimeError):
    """The generation was deleted before its control worker started (a failed upgrade): its runner exits too."""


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


async def wait_started(settings: Settings, generation: str) -> None:
    """Return once the generation's control worker is through its start; raise if the generation is deleted first."""
    directory = generations.generations_dir(settings.data_dir)
    while not generations.started(directory, generation):
        if all(g.id != generation for g in generations.all_generations(directory)):
            msg = f"generation {generation} was deleted before its control worker started"
            raise GenerationGoneError(msg)
        await asyncio.sleep(START_POLL_S)


async def _connect(
    settings: Settings, http: httpx.AsyncClient, stack: AsyncExitStack
) -> tuple[TemporalClients, Reissue | None]:
    """
    Connect to Temporal, a client per namespace on one connection (`namespaces.py`); return it and its JWT's reissue.

    With `temporal.jwt`, with a JWT from the API reaching the namespaces of its pools' projects alone, kept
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


async def _make_current(
    clients: TemporalClients, served: Served, http: httpx.AsyncClient, settings: Settings, who: Who
) -> list[ProjectWorkflows]:
    """Make the projects it serves current (`_factory`'s is the control worker's): resolve their refusals and holds."""
    projects = [p for p in served.projects if not is_factory(p.project)]
    await make_current(clients, replace(served, projects=projects))
    if served.current:
        for loaded in projects:
            await resolve_refusals(http, settings.api_url, loaded.project, who)
            await release_route_holds(http, settings.api_url, loaded.project, loaded.version, runner=True)
    return projects


async def _refuse_now(http: httpx.AsyncClient, settings: Settings, served: Served, who: Who) -> None:
    """Notify an older generation's `machine` refusals: it never watches, so no round would."""
    if not served.current:
        machine = [r for r in served.refused if r.refusal_class == RefusalClass.MACHINE]
        await notify_refused(http, settings.api_url, machine, who)


def _log_started(
    settings: Settings, generation: str | None, machine_: Machine, projects: list[ProjectWorkflows]
) -> None:
    queues = [q for pool in machine_.slots for q in (runner_queue(pool), machine_queue(pool, machine_.id))]
    queues += [p.task_queue for p in projects]
    get_logger("fact.worker").info(
        "worker_started",
        role="runner",
        generation=generation,
        machine=machine_.id,
        slots=next((s.machine.size for s in machine_.slots.values()), 0),
        queues=queues,
        address=settings.temporal.address,
    )


async def run_runner(generation: str | None = None, options: RunnerOptions | None = None) -> None:
    options = options or RunnerOptions()
    settings = get_settings()
    configure_logging(settings.env)
    settings = checked_settings(settings, os.environ)
    if problem := pools_problem(settings, options.pools):
        raise ValueError(problem)
    if generation is not None:
        await wait_started(settings, generation)
    # each pool's token, never the factory's credential
    headers = runner_headers(settings, machine_id := options.machine_id or default_machine_id())
    async with api_http(settings, HTTP_TIMEOUT_S, headers) as http, AsyncExitStack() as stack:
        clients, reissue = await _connect(settings, http, stack)
        holds: dict[str, str] = {}  # a pool held, and why: Docker unavailable on a `docker` pool (no new run then)
        pools = runner_pools(settings, clients, options, generation=generation, holds=holds)
        machine_ = Machine(machine_id, pools.slots, pools=pools.pools)
        unserved = ServingHolds(pools.served, replaces=replaces_older(settings, generation))
        run_github = await api_github(http, settings.api_url, settings.github_api_url)  # None: the API has no App
        await start_runner_reports(settings, http, stack, run_github)  # fact's own bugs to the factory's Sentry
        local = LocalRunner(settings, github=run_github)
        # it acts on its steps' streams at once; it reads the usage endpoint only once it knows it is the newest
        usage = UsageWatch(
            http,
            settings.api_url,
            machine_.id,
            pools.served,
            settings.claude,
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
            holds=ChainMap(holds, pools.switching, unserved),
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
        refs = await (registry := ApiRegistry(http, settings.api_url, runner=True)).projects()
        bases = Bases.of(settings, local.remote_url, api_base_token(http, settings.api_url))  # one per process
        served = await in_namespaces(clients, await serve(settings, local, generation, refs, bases=bases))
        await _refuse_now(http, settings, served, runner_who(machine_))
        usage.newest = lambda: still_newest(settings, served)  # a draining generation never reads the endpoint
        control = await run_scoped(stack, settings, http, github=run_github is not None)
        workers = VersionWorkers(clients, settings, http, local, None, machine_, run_github=run_github, control=control)

        builtins = await builtin_versions(settings, factory := await factory_sha(), workers, served, refs, pools=pools)
        stack.push_async_callback(builtins.aclose)
        versions = config_rounds(workers, served, registry, bases, factory, parts=(pools, docker_watch, builtins))
        # the weekly build of the images it serves, by the newest generation alone (`sandbox_refresh.py`)
        stack.push_async_callback(
            stop_task, asyncio.get_running_loop().create_task(refresh_served(settings, pools, served, versions))
        )
        # it reads its pools again: one joined or left with no restart, advertised and loaded at once
        reading = keep_reading(
            pools, http, machine_.id, type(settings), reissue=reissue, wakes=Wakes(advertiser.woken, versions.woken)
        )
        stack.push_async_callback(stop_task, asyncio.get_running_loop().create_task(reading))
        stack.push_async_callback(versions.aclose)
        await versions.start(served.projects, served.draining, {r.name: r.home for r in refs}, served.refused)
        projects = await _make_current(clients, served, http, settings, runner_who(machine_))
        await builtins.sync()  # each project's built-in workflows, whether its own load or not
        unserved.started(
            lambda pool: versions.workers.serves(pool_owner(pool)) and workers.serves(pool), advertiser.woken
        )
        _log_started(settings, generation, machine_, projects)
        watcher = asyncio.get_running_loop().create_task(versions.run(settings.worker.config_poll_seconds))
        stack.push_async_callback(stop_task, watcher)  # before the workers stop: no swap half done
        # on this (the event-loop) thread: the keep-awake hold lasts only while its calling thread lives
        keeper = KeepAwake(enabled=settings.worker.keep_awake)
        await watch_active_runs(keeper, api_active_runs(settings.api_url, http))  # until canceled
