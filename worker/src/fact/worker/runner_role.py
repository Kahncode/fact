"""
`python -m fact.worker --role runner` (`fact runner`): everything that touches a workspace, on one machine.

A runner hosts its pools' projects (`docs/spec/16-decisions.md`, Project isolation): for each project of the pools it
serves (`GET /api/v1/runner/projects`) but the factory's, it loads the project from its home at a pinned SHA, checks it
with `fact.sdk.check` and serves its workflows on `wf-<project>` and its control activities on the project's `control`
queue, in the project's namespace, on the credentials of the run each acts for (`run_scoped`, `fact.worker.run_scope`:
run tokens asked with its pool tokens, GitHub tokens through the API). The newest generation's runner makes those
versions current, records them in its generation, and follows each project's `.fact/` changes with the config rounds
(`config_versions.py`), loading the new version beside the old and draining the old one; a project served by several
runners has them all poll, and Temporal gives each task to one. It holds no GitHub App key and no service token: its
settings and environment are checked at its start (`fact.core.runner_auth.factory_secrets_held`), and it refuses to
start with any.

A runner serves one or more runner pools, each keyed `<project>/<pool>` with its own pool token and its own slots
(`runner.pools` and `--pool`; without any, every pool its credential may serve but `github` ones, as the one `fact dev`
starts does: `runner_pools.py`). It builds each version's sandbox images (`docker`) and joins its build id: for each, every workspace activity on its machine's queue
`runner-<project>.<pool>-<machine id>`, and `prepare_workspace` on the pool's `runner-<project>.<pool>`
(`version_workers.py`). A run's later workspace activities name the machine's queue in their handle, so they stick to
the machine that prepared its workspace until teardown. It holds at most its slots of a pool's workspaces at once (the
entry's, else `--slots`, else the pool's `max_concurrent_runs`), polls the pool's queue only while one is free, and
frees it at teardown (`slots.py`): a full pool never stops another from taking a run. It advertises its free slots to the API every 30 s
(`capacity.py`); while it is the newest generation's runner it watches its Claude account's usage and, once a window
reaches its reserve, pauses every pool it serves until the window's reset (`usage_watch.py`). With `--generation` it
starts only once the generation's control worker is through its start, then records the home SHAs it loads. While
its pool's runs are active it keeps Windows awake (`keep_awake.py`). Without Docker it stays up: it holds its `docker`
pools (0 free slots, the reason in its heartbeat), sends one `machine` refusal for itself, runs `docker info` again
each config round and, once it answers, resolves the refusal and loads the pool's projects (`docker_watch.py`).

Every token its commands need, and the identity its clones commit as, come from the API
for its runs (`run_github.py`). Every call it makes to the API carries the pool token of each pool it serves and its
machine id (`fact.core.runner_auth`), else the factory's credential, and goes to `runner` routes only. With `temporal.jwt` on it
connects to Temporal with a JWT the API issues and replaces it before it expires (`temporal_jwt.py`), over TLS with
`temporal.tls`.
"""

import asyncio
import os
from collections.abc import Callable, Mapping
from contextlib import AsyncExitStack
from dataclasses import dataclass, replace
from pathlib import Path

import httpx
from fact.core import generations
from fact.core.activity_contract import machine_queue, runner_queue
from fact.core.factory_project import is_factory
from fact.core.logging import configure_logging, get_logger
from fact.core.refusals import RefusalClass
from fact.core.runner_auth import (
    default_machine_id,
    factory_secrets_held,
    runner_headers,
    token_problem,
    without_factory_secrets,
)
from fact.core.settings import Settings, get_settings
from fact.worker.capacity import Advertiser
from fact.worker.client import api_http, connect
from fact.worker.config_versions import ConfigVersions
from fact.worker.docker_watch import DockerWatch
from fact.worker.generation import make_current, serve, still_newest
from fact.worker.keep_awake import KeepAwake, api_active_runs, watch_active_runs
from fact.worker.loader import factory_sha
from fact.worker.namespaces import TemporalClients
from fact.worker.process import HTTP_TIMEOUT_S, run_scoped, runner_who, stop_task, version_ops
from fact.worker.refusals import notify_refused, resolve_refusals
from fact.worker.registry import ApiRegistry
from fact.worker.run_github import api_github
from fact.worker.runner_pools import RunnerPools
from fact.worker.runners import LocalRunner
from fact.worker.temporal_jwt import TemporalJwts, keep_fresh
from fact.worker.usage_watch import UsageWatch, bills_api
from fact.worker.version_workers import Machine, VersionWorkers

START_POLL_S = 1.0  # how often a generation's runner looks whether its control worker is through its start


class GenerationGoneError(RuntimeError):
    """The generation was deleted before its control worker started (a failed upgrade): its runner exits too."""


@dataclass(frozen=True)
class RunnerOptions:
    pools: tuple[str, ...] = ()  # `<project>/<pool>` each, beside `runner.pools`; none at all: every pool it may serve
    slots: int | None = None  # per pool; None: the pool's `max_concurrent_runs`
    machine_id: str | None = None  # None: this host's name


def _held(holds: dict[str, str]) -> Callable[[str], Callable[[], bool]]:
    """Whether a pool's slots take no new run: the pool held (Docker unavailable)."""
    return lambda pool: lambda: pool in holds


async def runner_pools(  # noqa: PLR0913 - what a runner's pools are made of
    http: httpx.AsyncClient,
    settings: Settings,
    clients: TemporalClients | None,
    options: RunnerOptions,
    *,
    generation: str | None,
    holds: dict[str, str],
) -> RunnerPools:
    """Return the pools the runner serves, with their slots and settings (`runner_pools.py`)."""
    pools = RunnerPools(
        http,
        settings,
        clients,
        named=options.pools,
        slots=options.slots,
        generation=generation,
        on_hold=_held(holds),
    )
    await pools.start()
    return pools


async def wait_started(settings: Settings, generation: str) -> None:
    """Return once the generation's control worker is through its start; raise if the generation is deleted first."""
    directory = generations.generations_dir(settings.data_dir)
    while not generations.started(directory, generation):
        if all(g.id != generation for g in generations.all_generations(directory)):
            msg = f"generation {generation} was deleted before its control worker started"
            raise GenerationGoneError(msg)
        await asyncio.sleep(START_POLL_S)


async def _connect(settings: Settings, http: httpx.AsyncClient, stack: AsyncExitStack) -> TemporalClients:
    """
    Connect to Temporal, a client per namespace on one connection (`namespaces.py`).

    With `temporal.jwt`, with a JWT from the API reaching the namespaces of its pools' projects and the factory's, kept
    fresh until the stack closes: set on the connection, each refresh reaches every namespace's client.
    """
    if not settings.temporal.jwt:
        return TemporalClients(await connect(settings), settings.temporal)
    jwts = TemporalJwts(http, settings.api_url)
    first = await jwts.issue()
    client = await connect(settings, api_key=first.token)
    refreshing = asyncio.get_running_loop().create_task(keep_fresh(client, jwts, first))
    stack.push_async_callback(stop_task, refreshing)
    return TemporalClients(client, settings.temporal)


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
    if problem := token_problem(settings):
        raise ValueError(problem)
    return without_factory_secrets(settings)


async def run_runner(generation: str | None = None, options: RunnerOptions | None = None) -> None:
    options = options or RunnerOptions()
    settings = get_settings()
    configure_logging(settings.env)
    log = get_logger("fact.worker")
    settings = checked_settings(settings, os.environ)
    if generation is not None:
        await wait_started(settings, generation)
    machine_id = options.machine_id or default_machine_id()
    headers = runner_headers(settings, machine_id)  # each pool's token, else the factory's credential
    async with api_http(settings, HTTP_TIMEOUT_S, headers) as http, AsyncExitStack() as stack:
        clients = await _connect(settings, http, stack)
        holds: dict[str, str] = {}  # a pool held, and why: Docker unavailable on a `docker` pool (no new run then)
        pools = await runner_pools(http, settings, clients, options, generation=generation, holds=holds)
        machine_ = Machine(machine_id, pools.slots, pools=pools.pools)
        run_github = await api_github(http, settings.api_url, settings.github_api_url)  # None: the API has no App
        local = LocalRunner(settings, github=run_github)
        # until the runner knows its generation it reads and writes nothing; then only as the newest one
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
        )
        machine_ = replace(machine_, on_usage=advertiser.after_step)
        advertising = asyncio.get_running_loop().create_task(advertiser.run())
        stack.push_async_callback(stop_task, advertising)
        docker_watch = DockerWatch(http, settings.api_url, runner_who(machine_), pools.docker, holds, cwd=Path.cwd())
        await docker_watch.check()  # before loading: without Docker it holds and refuses once, and the rounds load later
        registry = ApiRegistry(http, settings.api_url, runner=True)
        refs = await registry.projects()
        served = await serve(settings, local, generation, refs)
        if not served.current:  # an older generation never watches: its `machine` refusals are notified now
            machine = [r for r in served.refused if r.refusal_class == RefusalClass.MACHINE]
            await notify_refused(http, settings.api_url, machine, runner_who(machine_))
        usage.newest = lambda: still_newest(settings, served)  # a draining generation neither reads nor writes
        control = await run_scoped(stack, settings, http, github=run_github is not None)
        workers = VersionWorkers(clients, settings, http, local, None, machine_, run_github=run_github, control=control)

        async def before_round() -> None:
            await pools.refresh()  # every-pool mode: a project registered since is served
            await docker_watch.check()

        ops = version_ops(workers, served, await factory_sha(), registry, before_round=before_round)
        versions = ConfigVersions(ops, watch=lambda: still_newest(settings, served))
        stack.push_async_callback(versions.aclose)
        await versions.start(served.projects, served.draining, {r.name: r.home for r in refs}, served.refused)
        projects = [p for p in served.projects if not is_factory(p.project)]  # `_factory`'s is the control worker's
        await make_current(clients, replace(served, projects=projects))
        if served.current:
            for loaded in projects:
                await resolve_refusals(http, settings.api_url, loaded.project, runner_who(machine_))
        queues = [q for pool in machine_.slots for q in (runner_queue(pool), machine_queue(pool, machine_.id))]
        queues += [p.task_queue for p in projects]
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
