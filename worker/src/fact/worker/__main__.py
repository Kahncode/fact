"""
`python -m fact.worker [--generation ID]`: run the workers until interrupted.

With `--generation`, it serves that worker generation (`generation.py`): each project at the generation's home SHA,
and only the newest generation makes its versions current. Without it, every project at its head, made current. The
projects are the project registry, read from the API (`registry.py`) at start and again every config round.
One workflow worker per served project on `wf-<project>` (versioned and pinned, see `deployments.py`), and for
each the `control` and workspace activity workers of the same version (`activity_workers.py`): every activity on the
queue of its spec's zone, the workspace ones on the queue of the project's runner pool (`runner-<pool>`). Every activity heartbeats through
`heartbeats.HeartbeatInterceptor`, and reads the run's experiments, which every workflow worker adds to each
activity call, through `experiments.run_experiments()`.
Startup deletes a leftover `fact-scheduler` Schedule (`scheduler.py`): the scheduler runs in the API now. While runs
are active the worker keeps Windows awake (`keep_awake.py`). Loading a version whose runner pool is `docker` builds
its sandbox images (`sandboxes.py`), and its workspace activities run on a `DockerRunner` with those images (one
container per run); when `docker info` fails the worker exits with a message naming Docker.
While it runs it loads each project's new `.fact/` versions beside the old ones and drains the old ones
(`config_versions.py`), without a restart. Started by `fact dev`, it stops once its stop file appears
(`fact.core.stop_file`): like Ctrl-C, the main task is cancelled and the workers shut down gracefully, so a running
agent step ends `AGENT_INTERRUPTED`.
"""

import argparse
import asyncio
import contextlib
import signal
import sys
from contextlib import AsyncExitStack

from fact.core import generations
from fact.core.activity_contract import CONTROL_QUEUE, runner_queue
from fact.core.github import GitHubApp, GitHubAppConfigError, shared_app
from fact.core.logging import configure_logging, get_logger
from fact.core.settings import Settings, get_settings
from fact.core.stop_file import stop_file_path, wait_for_stop_file
from fact.worker.client import api_http, connect
from fact.worker.config_versions import ConfigVersions, VersionOps
from fact.worker.deployments import set_current_version, version_drained
from fact.worker.generation import (
    Refused,
    Served,
    make_current,
    notify_refused,
    record_drained,
    record_replaced,
    serve,
    still_newest,
)
from fact.worker.keep_awake import KeepAwake, api_active_runs, watch_active_runs
from fact.worker.loader import ProjectWorkflows, config_tree, default_branch_sha, factory_sha, load_project
from fact.worker.refusals import resolve_refusals
from fact.worker.registry import ApiRegistry, Registry
from fact.worker.runners import LocalRunner
from fact.worker.sandboxes import DockerUnavailableError
from fact.worker.scheduler import delete_leftover_schedule
from fact.worker.version_workers import VersionWorkers

HTTP_TIMEOUT_S = 30.0
_background: set[asyncio.Task[None]] = set()  # keeps the stop-file watch referenced while it runs


def _cancel_on_ctrl_break() -> None:
    """On Windows, `fact dev` stops children with Ctrl-Break; drain the workers as for Ctrl-C."""
    if sys.platform != "win32":
        return
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    if task is not None:
        signal.signal(signal.SIGBREAK, lambda *_: loop.call_soon_threadsafe(task.cancel))


def _cancel_on_stop_file() -> None:
    """Drain the workers as for Ctrl-C once `fact dev` writes this process's stop file."""
    path = stop_file_path()
    task = asyncio.current_task()
    if path is None or task is None:
        return

    async def watch() -> None:
        await wait_for_stop_file(path)
        get_logger("fact.worker").info("stop_file_found", path=str(path))
        task.cancel()

    watcher = asyncio.get_running_loop().create_task(watch())
    _background.add(watcher)
    watcher.add_done_callback(_background.discard)


def _github_app(settings: Settings) -> GitHubApp | None:
    """Build the process's one GitHub App, or None when it is not configured (pushing and PRs then fail)."""
    try:
        return shared_app(settings)
    except GitHubAppConfigError as exc:
        get_logger("fact.worker").warning("github_app_unavailable", error=str(exc))
        return None


def _version_ops(workers: VersionWorkers, served: Served, factory: str, registry: Registry) -> VersionOps:
    """Return what the version manager does, on this process's Temporal client, git and API."""
    settings, local = workers.settings, workers.local

    async def head(home: str) -> str:
        return await default_branch_sha(local.remote_url(home), settings.pinned_dir)

    async def tree(current: ProjectWorkflows, sha: str) -> str:
        return await config_tree(local.remote_url(current.home), current.checkout, sha)

    async def load(project: str, home: str, sha: str) -> ProjectWorkflows:
        return await load_project(
            project, home, local.remote_url, settings.pinned_dir, factory, sha=sha, settings=settings
        )

    async def refused(item: Refused) -> None:
        await notify_refused(workers.http, settings.api_url, [item])

    async def make_current(loaded: ProjectWorkflows) -> None:
        await set_current_version(workers.client, loaded)
        await resolve_refusals(workers.http, settings.api_url, loaded.project)  # its version loads now

    return VersionOps(
        start=workers.run,
        head=head,
        tree=tree,
        load=load,
        make_current=make_current,
        drained=lambda p: version_drained(workers.client, p),
        refused=refused,
        replaced=lambda old, new: record_replaced(settings, served.generation, old, new),
        forgot=lambda p: record_drained(settings, served.generation, p),
        homes=lambda: _homes(registry),
    )


async def _homes(registry: Registry) -> dict[str, str]:
    return {ref.name: ref.home for ref in await registry.projects()}


async def _stop_task(task: asyncio.Task[None]) -> None:
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


async def run(generation: str | None = None) -> None:
    _cancel_on_ctrl_break()
    _cancel_on_stop_file()
    settings = get_settings()
    configure_logging(settings.env)
    client = await connect(settings)
    log = get_logger("fact.worker")
    github = _github_app(settings)
    runner = LocalRunner(settings, github=github)
    async with api_http(settings, HTTP_TIMEOUT_S) as http, AsyncExitStack() as stack:
        registry = ApiRegistry(http, settings.api_url)
        refs = await registry.projects()  # the project registry, the API's: fact.yaml names none
        served = await serve(settings, runner, generation, refs)
        projects = served.projects
        # a transient failure is retried (and notified if it lasts) by the config rounds of the worker that watches
        await notify_refused(
            http, settings.api_url, [r for r in served.refused if r.incompatible or not served.current]
        )
        workers = VersionWorkers(client, settings, http, runner, github)
        ops = _version_ops(workers, served, await factory_sha(), registry)
        versions = ConfigVersions(ops, watch=lambda: still_newest(settings, served))
        stack.push_async_callback(versions.aclose)
        homes = {ref.name: ref.home for ref in refs}  # each one watched, a refused one included
        await versions.start(projects, served.draining, homes, served.refused)
        await make_current(client, served)
        if served.current:
            for loaded in projects:
                await resolve_refusals(http, settings.api_url, loaded.project)
        if generation is not None:  # `fact dev` takes a newest generation exiting before this for a failed upgrade
            generations.mark_started(generations.generations_dir(settings.data_dir), generation)
        await delete_leftover_schedule(client)
        pools = sorted({runner_queue(p.pool.name) for p in projects})  # the queues of the pools its projects use
        queues = [CONTROL_QUEUE, *pools, *(p.task_queue for p in projects)]
        log.info(
            "worker_started",
            generation=generation,
            current=served.current,
            queues=queues,
            address=settings.temporal.address,
        )
        watcher = asyncio.get_running_loop().create_task(versions.run(settings.worker.config_poll_seconds))
        stack.push_async_callback(_stop_task, watcher)  # before the workers stop: no swap half done
        # on this (the event-loop) thread: the keep-awake hold lasts only while its calling thread lives
        keeper = KeepAwake(enabled=settings.worker.keep_awake)
        await watch_active_runs(keeper, api_active_runs(settings.api_url, http))  # until cancelled


def _args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m fact.worker")
    parser.add_argument("--generation", help="the worker generation to serve (`<data_dir>/run/generations/<id>.json`)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = _args(argv)
    try:
        asyncio.run(run(args.generation))
    except KeyboardInterrupt, asyncio.CancelledError:
        get_logger("fact.worker").info("worker_stopped")
    except DockerUnavailableError as exc:  # a project uses the docker pool: the worker cannot serve it
        get_logger("fact.worker").error("docker_unavailable", error=str(exc))
        sys.exit(f"fact worker: {exc}")


if __name__ == "__main__":
    main()
