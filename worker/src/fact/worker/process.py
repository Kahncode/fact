"""
What both worker roles (`control_role.py`, `runner_role.py`) share as a process: stopping, the GitHub App, versions.

Started by `fact dev`, a worker stops once its stop file appears (`fact.core.stop_file`), or on Windows on Ctrl-Break:
like Ctrl-C, the main task is canceled and the workers shut down gracefully, so a running agent step ends
`AGENT_INTERRUPTED`. `version_ops` is what the role's `ConfigVersions` does when a project's `.fact/` moves. Only a
runner watches projects: the control worker serves the factory project alone, which no config round watches, so its
ops only notify and resolve its own refusals and record its generation. A runner loads the new version (building its
sandbox images), has the API record its repositories (`version_repositories.admit`, through its `runner` route), runs
its workers, makes it current, records the swap in its generation, and notifies a refusal of its pools' projects
through its `runner` routes: a version's (`project`, `access`, a sandbox that does not build), its own machine
failing (`machine_refused:runner:<id>:<cause>`), and a `factory` refusal of one of its projects (a `fact` range, a
shared home: `factory_refused:<cause>:<subject>`, addressed to the factory and naming the project, also recorded in its
generation), each of which it resolves itself once the cause passes or a version of the project is made current. A project the registry no longer lists, or that the runner still keeps pins of (or its generation record
still holds) without the registry listing it, is dropped: the runner removes its pins and forgets it in its
generation last, once the rest is gone; its Temporal deployment goes with the project's namespace, which the API
deletes with the project.

`run_scoped` builds the run-scoped credentials of a project's control activities (`fact.worker.run_scope`).
"""

import asyncio
import contextlib
import signal
import sys
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AsyncExitStack
from typing import Any

import httpx
from fact.core import generations
from fact.core.github import GitHubApp, GitHubAppConfigError, shared_app
from fact.core.logging import get_logger
from fact.core.pools import pool_owner
from fact.core.refusals import FACTORY_REFUSED, VERSION_REFUSED, RefusalWorker, runner_machine_prefix
from fact.core.settings import Settings
from fact.core.stop_file import stop_file_path, wait_for_stop_file
from fact.worker.bases import Bases
from fact.worker.config_heads import ConfigHeads, RecordedPushes
from fact.worker.deployments import set_current_version, version_drained
from fact.worker.generation import Refused, Served
from fact.worker.generation_records import record_drained, record_dropped, record_replaced
from fact.worker.load_errors import SECRET, WorkflowLoadError
from fact.worker.loader import ProjectWorkflows, config_tree, default_branch_sha, load_project
from fact.worker.project_pins import pinned_projects, remove_project_pins
from fact.worker.refusals import (
    Who,
    notify_refused,
    refusal_key,
    resolve_key,
    resolve_refusals,
    sweep_control,
    sweep_runner,
)
from fact.worker.registry import Registry
from fact.worker.route_holds import release_route_holds
from fact.worker.run_scope import RunScopedGitHub, RunTokens, run_http, scoped_github
from fact.worker.version_activities import ControlCredentials
from fact.worker.version_ops import VersionOps
from fact.worker.version_repositories import admit
from fact.worker.version_workers import Machine, VersionWorkers

HTTP_TIMEOUT_S = 30.0
_background: set[asyncio.Task[None]] = set()  # keeps the stop-file watch referenced while it runs


def cancel_on_ctrl_break() -> None:
    """On Windows, `fact dev` stops children with Ctrl-Break; drain the workers as for Ctrl-C."""
    if sys.platform != "win32":
        return
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    if task is not None:
        signal.signal(signal.SIGBREAK, lambda *_: loop.call_soon_threadsafe(task.cancel))


def cancel_on_stop_file() -> None:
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


def github_app(settings: Settings) -> GitHubApp | None:
    """Build the process's one GitHub App, or None when it is not configured (pushing and PRs then fail)."""
    try:
        return shared_app(settings)
    except GitHubAppConfigError as exc:
        get_logger("fact.worker").warning("github_app_unavailable", error=str(exc))
        return None


async def stop_task(task: asyncio.Task[None]) -> None:
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


async def run_scoped(
    stack: AsyncExitStack, settings: Settings, http: httpx.AsyncClient, *, github: bool
) -> ControlCredentials:
    """
    Return the run-scoped credentials of a project's control activities (`fact.worker.run_scope`).

    Their run tokens are asked with this process's credential (`http`: a runner's pool tokens); `github` False (the
    API has no GitHub App): no GitHub access either.
    """
    scoped = await stack.enter_async_context(run_http(RunTokens(http, settings.api_url), HTTP_TIMEOUT_S))
    tokens = scoped_github(scoped, settings.api_url, settings.github_api_url)
    access = RunScopedGitHub(tokens, api_url=settings.github_api_url) if github else None
    return ControlCredentials(scoped, access, tokens)


def _control_ops(workers: VersionWorkers) -> dict[str, Any]:
    """
    Return the control worker's: notify and resolve its refusals; it watches no project, so none other is done.

    The factory project it serves is never watched (`config_versions.py`): a new version of it comes with a new
    generation only, so nothing is ever made current, replaced, drained or dropped by its rounds.
    """
    settings = workers.settings

    async def make_current(loaded: ProjectWorkflows) -> None:
        await set_current_version(workers.clients.of(loaded.project), loaded)

    async def refused(item: Refused) -> None:
        await notify_refused(workers.http, settings.api_url, [item])

    async def resolve(key: str) -> None:
        await resolve_key(workers.http, settings.api_url, key)

    async def sweep(failing: set[str]) -> None:
        await sweep_control(workers.http, settings.api_url, failing)

    return {
        "make_current": make_current,
        "refused": refused,
        "replaced": lambda *_: None,
        "forgot": lambda _: None,
        "resolve": resolve,
        "sweep": sweep,
    }


def runner_who(machine: Machine | None) -> Who:
    """Return the runner as a refusal names it: its machine id and the pools it serves, as they are then."""
    if machine is None:
        return Who(RefusalWorker.RUNNER)
    return Who(RefusalWorker.RUNNER, machine.id, machine.slots)


def _runner_pins(settings: Settings, served: Served) -> dict[str, Any]:
    """Return what a runner keeps of its projects on disk (`kept`) and how it drops a deleted one (`drop`)."""

    async def drop(project: str) -> None:  # the record forgets it last: until then, a restart finds it to drop again
        await asyncio.to_thread(remove_project_pins, settings.pinned_dir, project)
        record_dropped(settings, served.generation, project)

    async def kept() -> set[str]:
        pinned = await asyncio.to_thread(pinned_projects, settings.pinned_dir)
        if served.generation is None:
            return pinned
        record = generations.read(generations.generations_dir(settings.data_dir), served.generation)
        return pinned | {*record.projects, *record.configs, *record.draining, *record.incompatible, *record.builtins}

    return {"drop": drop, "kept": kept}


def _runner_ops(workers: VersionWorkers, served: Served) -> dict[str, Any]:
    """
    Return a runner's bookkeeping: make its projects' versions current, record swaps, notify their refusals.

    Through its `runner` routes, which its pool tokens pass for its pools' projects only.
    """
    settings, who = workers.settings, runner_who(workers.machine)

    async def make_current(loaded: ProjectWorkflows) -> None:
        await set_current_version(workers.clients.of(loaded.project), loaded)
        await resolve_refusals(workers.http, settings.api_url, loaded.project, who)  # its version loads now
        await release_route_holds(workers.http, settings.api_url, loaded.project, loaded.version, runner=True)

    async def refused(item: Refused) -> None:
        await notify_refused(workers.http, settings.api_url, [item], who)

    async def resolve(key: str) -> None:
        own = who.machine_id is not None and key.startswith(runner_machine_prefix(who.machine_id))
        if own or key.startswith((VERSION_REFUSED, FACTORY_REFUSED)):  # its machine's, its projects' or theirs to fix
            await resolve_key(workers.http, settings.api_url, key, who)

    async def sweep(failing: set[str]) -> None:
        if who.machine_id:
            await sweep_runner(workers.http, settings.api_url, who, failing)

    return {
        **_runner_pins(settings, served),
        "make_current": make_current,
        "refused": refused,
        "replaced": lambda old, new: record_replaced(settings, served.generation, old, new),
        "forgot": lambda version: record_drained(settings, served.generation, version),
        "resolve": resolve,
        "sweep": sweep,
        "key": lambda item: refusal_key(item, who),
    }


def version_ops(  # noqa: PLR0913 - a runner's round hooks
    workers: VersionWorkers,
    served: Served,
    factory: str,
    registry: Registry,
    *,
    before_round: Callable[[], Awaitable[None]] | None = None,
    settings_now: Callable[[], Settings] | None = None,
    bases: Bases | None = None,
    pushes: Callable[[], Mapping[str, RecordedPushes]] | None = None,
) -> VersionOps:
    """
    Return what the version manager does, on this process's Temporal client, git and API, by its role.

    `before_round` checks the machine each round (a runner's `docker info`). `settings_now`: the settings a version
    loads with, as last read (a runner's, which reads its pools again: `runner_pools.RunnerPools.reread`). `bases`: what
    resolves its projects' bases (`fact.worker.bases`, with the runner's token route), each ref asked once a round.
    `pushes`: the heads the API recorded from GitHub's `push` webhook, as the registry last read them
    (`ApiRegistry.pushes`), taken instead of `git ls-remote` but every `worker.config_fallback_seconds`
    (`fact.worker.config_heads`); without them every home and base is asked each round.
    """
    settings, local = workers.settings, workers.local
    bases = bases or Bases.of(settings, local.remote_url)
    control = workers.machine is None

    async def ask(home: str) -> str:
        # the first project this machine watches is asked before any load made the folder git runs in
        settings.pinned_dir.mkdir(parents=True, exist_ok=True)
        return await default_branch_sha(local.remote_url(home), settings.pinned_dir)

    heads = ConfigHeads(ask, bases, settings.worker.config_fallback_seconds)

    async def tree(current: ProjectWorkflows, sha: str) -> str:
        return await config_tree(local.remote_url(current.home), current.home_clone, sha)

    async def load(project: str, home: str, sha: str) -> ProjectWorkflows:
        # only a runner builds (or finds) its sandbox images: the control worker runs no container (nor watches one)
        try:
            version = await load_project(
                project,
                home,
                local.remote_url,
                settings.pinned_dir,
                factory,
                sha=sha,
                settings=settings_now() if settings_now is not None else settings,
                build_sandboxes=not control,
                bases=bases,
            )
        except WorkflowLoadError as exc:
            if workers.machine is not None and exc.cause == SECRET and exc.pool:  # its heartbeat names them
                workers.machine.missing_secrets[exc.pool] = sorted(exc.subject.split(","))
            raise
        if workers.machine is not None:
            for pool in [p for p in workers.machine.missing_secrets if pool_owner(p) == project]:
                del workers.machine.missing_secrets[pool]
        # the version's repositories, recorded by the API: the one serving it decides
        await admit(workers.http, settings.api_url, version, runner=not control)
        return version

    async def homes() -> dict[str, str]:
        listed = {ref.name: ref.home for ref in await registry.projects()}
        heads.read(listed, pushes() if pushes is not None else {})
        return listed

    return VersionOps(
        start=workers.run,
        head=heads.head,
        tree=tree,
        load=load,
        drained=lambda p: version_drained(workers.clients.of(p.project), p),
        homes=homes,
        before_round=before_round,
        base=heads.base,
        new_round=bases.new_round,
        **(_control_ops(workers) if control else _runner_ops(workers, served)),
    )
