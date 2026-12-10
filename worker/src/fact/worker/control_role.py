"""
`python -m fact.worker --role control`: the workflows and the control activities, no workspace.

One workflow worker per served project version on `wf-<project>` (versioned and pinned, `deployments.py`), with the
version's control activities on the `control` queue (`version_workers.py`), both in the project's own namespace
(`namespaces.py`, which it registers first; `_factory`'s and `fire_schedule` in the factory's). It loads the registered projects (the
project registry, read from the API, `registry.py`), checks that each sandbox a `docker` version names has its folder
but builds no image and needs no Docker (the runners build them), makes their versions current (the newest
generation only), notifies the versions it refused, and while it runs loads each project's new `.fact/` versions
beside the old ones and drains the old ones (`config_versions.py`). Each project's control activities run on the
credentials of the run they act for (`run_scoped`, `fact.worker.run_scope`); the factory project's keep the App and
this process's credential. With `--generation`, it records the
home SHAs the generation's first start loads, then marks the generation started, which the generation's runner waits
for. Startup deletes a leftover `fact-scheduler` Schedule (`scheduler.py`): the scheduler runs in the API now. A worker
that makes its versions current also serves the factory workflow, `fire_schedule`, unversioned on the `factory` queue
(`factory_worker.py`), until a newer generation is recorded (`still_newest`, asked each config round).
"""

import asyncio
from contextlib import AsyncExitStack

import httpx
from fact.core import generations
from fact.core.activity_contract import CONTROL_QUEUE, FACTORY_QUEUE
from fact.core.github import GitHubApp
from fact.core.logging import configure_logging, get_logger
from fact.core.refusals import RefusalClass
from fact.core.settings import Settings, get_settings
from fact.worker.client import api_http, connect
from fact.worker.config_versions import ConfigVersions
from fact.worker.factory_worker import factory_worker, serve_while_current
from fact.worker.generation import make_current, serve, still_newest
from fact.worker.loader import factory_sha
from fact.worker.namespaces import TemporalClients
from fact.worker.process import HTTP_TIMEOUT_S, github_app, stop_task, version_ops
from fact.worker.refusals import notify_refused, resolve_refusals
from fact.worker.registry import ApiRegistry
from fact.worker.route_holds import release_route_holds
from fact.worker.run_scope import RunScopedGitHub, RunTokens, run_http, scoped_github
from fact.worker.runners import LocalRunner
from fact.worker.scheduler import delete_leftover_schedule
from fact.worker.version_activities import ControlCredentials
from fact.worker.version_workers import VersionWorkers


async def run_scoped(
    stack: AsyncExitStack, settings: Settings, http: httpx.AsyncClient, app: GitHubApp | None
) -> ControlCredentials:
    """
    Return the run-scoped credentials of the projects' control activities (`fact.worker.run_scope`).

    Their run tokens are asked with this process's credential (`http`); without the App here, no GitHub access either.
    """
    scoped = await stack.enter_async_context(run_http(RunTokens(http, settings.api_url), HTTP_TIMEOUT_S))
    tokens = scoped_github(scoped, settings.api_url, settings.github_api_url)
    github = RunScopedGitHub(tokens, api_url=settings.github_api_url) if app is not None else None
    return ControlCredentials(scoped, github, tokens)


async def run_control(generation: str | None = None) -> None:
    settings = get_settings()
    configure_logging(settings.env)
    clients = TemporalClients(await connect(settings), settings.temporal)  # one per namespace, one connection
    log = get_logger("fact.worker")
    github = github_app(settings)
    local = LocalRunner(settings)  # its clone URLs only: the control worker prepares no workspace
    async with api_http(settings, HTTP_TIMEOUT_S) as http, AsyncExitStack() as stack:
        registry = ApiRegistry(http, settings.api_url)
        refs = await registry.projects()  # the project registry, the API's: fact.yaml names none
        served = await serve(settings, local, generation, refs, build_sandboxes=False)
        projects = served.projects
        # `versions.start` notifies every refusal but a `machine` one, which the config rounds of the worker that
        # watches retry (and notify if it lasts); an older generation never watches, so it notifies them now
        if not served.current:
            machine = [r for r in served.refused if r.refusal_class == RefusalClass.MACHINE]
            await notify_refused(http, settings.api_url, machine)
        workers = VersionWorkers(
            clients, settings, http, local, github, control=await run_scoped(stack, settings, http, github)
        )
        versions = ConfigVersions(
            version_ops(workers, served, await factory_sha(), registry), watch=lambda: still_newest(settings, served)
        )
        stack.push_async_callback(versions.aclose)
        homes = {ref.name: ref.home for ref in refs}  # each one watched, a refused one included
        await versions.start(projects, served.draining, homes, served.refused)
        await make_current(clients, served)
        if served.current:
            for loaded in projects:
                await resolve_refusals(http, settings.api_url, loaded.project)
                await release_route_holds(http, settings.api_url, loaded.project, loaded.version)
        if generation is not None:  # `fact dev` takes a newest generation exiting before this for a failed upgrade
            generations.mark_started(generations.generations_dir(settings.data_dir), generation)
        await delete_leftover_schedule(clients.factory)
        queues = [CONTROL_QUEUE, *(p.task_queue for p in projects)]
        if served.current:  # an older generation only drains: the current control worker fires the schedules
            factory = asyncio.get_running_loop().create_task(
                serve_while_current(
                    factory_worker(clients.factory, settings.api_url, http),
                    lambda: still_newest(settings, served),
                    settings.worker.config_poll_seconds,
                )
            )
            stack.push_async_callback(stop_task, factory)
            queues.append(FACTORY_QUEUE)
        log.info(
            "worker_started",
            role="control",
            generation=generation,
            current=served.current,
            queues=queues,
            address=settings.temporal.address,
        )
        watcher = asyncio.get_running_loop().create_task(versions.run(settings.worker.config_poll_seconds))
        stack.push_async_callback(stop_task, watcher)  # before the workers stop: no swap half done
        await asyncio.Event().wait()  # until canceled: Ctrl-C, Ctrl-Break or the stop file
