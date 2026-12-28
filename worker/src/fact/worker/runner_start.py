"""The steps of a runner's start (`fact.worker.runner_role`): its connection to Temporal, what it serves made current."""

import asyncio
from contextlib import AsyncExitStack

import httpx
from fact.core.activity_contract import machine_queue, runner_queue
from fact.core.logging import get_logger
from fact.core.refusals import RefusalClass
from fact.core.runner_auth import serves_a_pool
from fact.core.settings import Settings
from fact.worker.client import connect
from fact.worker.generation import Served, make_current
from fact.worker.loader import ProjectWorkflows
from fact.worker.namespaces import TemporalClients
from fact.worker.process import stop_task
from fact.worker.refusals import Who, notify_refused, resolve_refusals
from fact.worker.route_holds import release_route_holds
from fact.worker.runner_config import Reissue
from fact.worker.temporal_jwt import TemporalJwts, keep_fresh
from fact.worker.version_needs import report_needs
from fact.worker.version_workers import Machine

logger = get_logger(__name__)


async def connect_runner(
    settings: Settings, http: httpx.AsyncClient, stack: AsyncExitStack
) -> tuple[TemporalClients, Reissue | None]:
    """
    Connect to Temporal, a client per namespace on one connection (`namespaces.py`); return it and its JWT's reissue.

    With `temporal.jwt`, with a JWT from the API reaching the namespaces of its pools' projects alone, kept
    fresh until the stack closes: set on the connection, each refresh reaches every namespace's client. The reissue
    asks for one at once, after the runner's pools changed, so a pool's project joined is reached without waiting.
    """
    if not settings.temporal.jwt:
        return TemporalClients(await connect(settings)), None
    jwts = TemporalJwts(http, settings.api_url)
    first = await jwts.issue()
    client = await connect(settings, api_key=first.token)
    fresh = keep_fresh(client, jwts, first, serving=lambda: serves_a_pool(http.headers))
    refreshing = asyncio.get_running_loop().create_task(fresh)
    stack.push_async_callback(stop_task, refreshing)

    async def reissue() -> None:
        try:
            client.api_key = (await jwts.issue()).token
        except httpx.HTTPError as exc:  # the refresh loop tries again before the current one expires
            logger.warning("temporal_jwt_reissue_failed", error=str(exc) or type(exc).__name__)

    return TemporalClients(client), reissue


async def make_served_current(
    clients: TemporalClients, served: Served, http: httpx.AsyncClient, settings: Settings
) -> None:
    """Make the projects it serves current, and resolve their refusals and routing holds."""
    await make_current(clients, served)
    if served.current:
        for loaded in served.projects:
            await _report_needs(http, settings.api_url, loaded)
            await resolve_refusals(http, settings.api_url, loaded.project)
            await release_route_holds(http, settings.api_url, loaded.project, loaded.version)


async def _report_needs(http: httpx.AsyncClient, api_url: str, version: ProjectWorkflows) -> None:
    """Report what the version its generation started with needs, best effort: until then its runs may go to any pool."""
    try:
        await report_needs(http, api_url, version)
    except httpx.HTTPError as exc:
        logger.warning("version_needs_not_reported", project=version.project, version=version.version, error=str(exc))


async def refuse_now(http: httpx.AsyncClient, settings: Settings, served: Served, who: Who) -> None:
    """Notify an older generation's `machine` refusals: it never watches, so no round would."""
    if not served.current:
        machine = [r for r in served.refused if r.refusal_class == RefusalClass.MACHINE]
        await notify_refused(http, settings.api_url, machine, who)


def log_started(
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
