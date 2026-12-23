"""
`python -m fact.worker --role control`: the factory's own workflows and control activities, no workspace.

It serves the factory project alone (`_factory`, AI edit and the factory's other work; `factory_loader.py`) and `fire_schedule`: no
project's code runs in the process that holds the GitHub App key and the service token
(`docs/spec/project-isolation.md`, Project isolation). Every other registered project's workflows and control activities
run on its own runners (`runner_role.py`), in its namespace. It loads the factory project from its own pin, its workflow
worker on `wf-_factory` (versioned and pinned, `deployments.py`) and its control activities on the `control` queue
(`version_workers.py`), both in the factory's namespace, with the App and this process's credential; checks that each
sandbox a `docker` version names has its folder but builds no image and needs no Docker (the runners build them),
makes the version current (the newest generation only) and notifies a refusal. The factory project is never watched by
the config rounds (`config_versions.py`): its new version comes with a new generation. With `--generation`, it records
the factory project's home SHA at the generation's first start, then marks the generation started, which the
generation's runner waits for. Startup deletes a leftover `fact-scheduler` Schedule (`scheduler.py`): the scheduler runs
in the API now. A worker that makes its versions current also serves the factory workflow, `fire_schedule`,
unversioned on the `factory` queue (`factory_worker.py`), until a newer generation is recorded (`still_newest`, asked
each config round). With a Sentry DSN it reports its errors (`error_reports.py`) and, while current, checks in to the
`control-worker` monitor every 5 minutes once Temporal answered (`error_monitor.py`).
"""

import asyncio
from contextlib import AsyncExitStack

from fact.core import generations
from fact.core.activity_contract import CONTROL_QUEUE, FACTORY_QUEUE
from fact.core.logging import configure_logging, get_logger
from fact.core.refusals import RefusalClass
from fact.core.settings import get_settings
from fact.worker.client import api_http, connect
from fact.worker.config_versions import ConfigVersions
from fact.worker.error_monitor import check_in_while_current
from fact.worker.error_reports import start_control_reports
from fact.worker.factory_worker import factory_worker, serve_while_current
from fact.worker.generation import make_current, serve, still_newest
from fact.worker.loader import factory_sha
from fact.worker.namespaces import TemporalClients
from fact.worker.process import HTTP_TIMEOUT_S, github_app, stop_task, version_ops
from fact.worker.refusals import notify_refused, resolve_refusals
from fact.worker.registry import ApiRegistry, FactoryRegistry
from fact.worker.route_holds import release_route_holds
from fact.worker.runners import LocalRunner
from fact.worker.scheduler import delete_leftover_schedule
from fact.worker.version_workers import VersionWorkers


async def run_control(generation: str | None = None) -> None:
    settings = get_settings()
    configure_logging(settings.env)
    reports = start_control_reports(settings)  # with a DSN: activity and workflow task errors to Sentry
    clients = TemporalClients(await connect(settings), settings.temporal)  # one per namespace, one connection
    log = get_logger("fact.worker")
    github = github_app(settings)
    local = LocalRunner(settings)  # its clone URLs only: the control worker prepares no workspace
    async with api_http(settings, HTTP_TIMEOUT_S) as http, AsyncExitStack() as stack:
        # the factory project alone, from the API's registry (fact.yaml names none): every other is its runners'
        registry = FactoryRegistry(ApiRegistry(http, settings.api_url))
        refs = await registry.projects()
        served = await serve(settings, local, generation, refs, build_sandboxes=False)
        projects = served.projects
        # `versions.start` notifies every refusal but a `machine` one, which the config rounds of the worker that
        # watches retry (and notify if it lasts); an older generation never watches, so it notifies them now
        if not served.current:
            machine = [r for r in served.refused if r.refusal_class == RefusalClass.MACHINE]
            await notify_refused(http, settings.api_url, machine)
        workers = VersionWorkers(clients, settings, http, local, github)
        versions = ConfigVersions(
            version_ops(workers, served, await factory_sha(), registry), watch=lambda: still_newest(settings, served)
        )
        stack.push_async_callback(versions.aclose)
        homes = {ref.name: ref.home for ref in refs}  # the factory project's: never watched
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
        if served.current and reports:  # the `control-worker` monitor: this worker and Temporal are up
            health = clients.factory.service_client.check_health
            monitor = asyncio.get_running_loop().create_task(
                check_in_while_current(health, lambda: still_newest(settings, served))
            )
            stack.push_async_callback(stop_task, monitor)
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
