"""
The projects a worker serves: every registered project at its head, or a worker generation's recorded home SHAs.

The registered projects come from the project registry (`fact.worker.registry`, the API's), never from `fact.yaml`.

`python -m fact.worker --generation <id>` serves generation `<id>` (`fact.core.generations`): each project is loaded
at the home SHA the record holds. A project the record does not hold yet is loaded at its head and recorded, but only
by the newest generation; an older one skips it, since it never had it. Only the newest generation makes its versions
current, so an older one started again (after a reboot, say) serves its pinned runs and takes no new ones.
A project version that fails to load (its workflows, its config, a `fact` range that excludes this fact version, or its
sandbox images) is refused: logged, skipped and, once the worker reaches the API, reported in an `error`
notification; every other project keeps running. The newest generation records the projects it refused as
incompatible (a version that fails `fact.sdk.check`, its range included: `IncompatibleProjectError`), and the API holds their tasks (`fact.core.generations.refused_incompatible`), as it does those whose
`.fact/project.yaml` in its own checkout excludes this fact version (`fact.core.project_config.incompatible`).
A generation also serves the versions its worker replaced while running and recorded as `draining`
(`config_versions.py`): each is loaded at its home SHA, never made current, and served until no run is pinned to it.
"""

import hashlib
from dataclasses import dataclass, field, replace
from pathlib import Path

import httpx
from fact.core import generations
from fact.core.enums import NotificationKind
from fact.core.generations import Generation
from fact.core.logging import get_logger
from fact.core.settings import ProjectRef, Settings
from fact.worker.deployments import set_current_version
from fact.worker.loader import (
    IncompatibleProjectError,
    ProjectWorkflows,
    WorkflowLoadError,
    factory_sha,
    load_project,
)
from fact.worker.runners import LocalRunner, RunnerError
from temporalio.client import Client

log = get_logger(__name__)


class DuplicateVersionError(RuntimeError):
    """Two registered projects share a build id: the process polls for one, so the other's runs would stall."""


class GenerationMismatchError(RuntimeError):
    """The worker runs from another factory checkout than its generation's pin."""


@dataclass(frozen=True)
class Refused:
    project: str
    error: str
    home_sha: str | None = None  # the version refused, once known
    sandbox: str | None = None  # the sandbox that could not be built, if that is why
    incompatible: bool = False  # its `fact` range excludes this fact version


@dataclass(frozen=True)
class Served:
    projects: list[ProjectWorkflows]
    current: bool  # makes its versions current: no generation, or the newest one
    refused: list[Refused] = field(default_factory=list)
    draining: list[ProjectWorkflows] = field(default_factory=list)  # replaced versions runs are still pinned to
    generation: str | None = None  # the generation served, if any


def _check_duplicates(loaded: list[ProjectWorkflows], project: ProjectWorkflows) -> None:
    clash = next((p for p in loaded if p.version == project.version), None)
    if clash is not None:  # one process polls a queue once per build id
        msg = f"projects {clash.project!r} and {project.project!r} share build id {project.version}: register their home once"
        raise DuplicateVersionError(msg)


async def load_projects(  # noqa: PLR0913 - options are keyword-only
    settings: Settings,
    runner: LocalRunner,
    factory: str,
    refs: list[ProjectRef],
    pins: dict[str, str] | None = None,
    *,
    only_pinned: bool = False,
    refused: list[Refused] | None = None,
) -> list[ProjectWorkflows]:
    """
    Load every registered project (`refs`), at `pins[name]` when given, else at its head; a failing one is skipped.

    With `only_pinned`, the projects `pins` does not name are skipped. Each failing one is appended to `refused`.

    Raise `DuplicateVersionError` when two projects share a build id (one home repository at one SHA).
    """
    loaded: list[ProjectWorkflows] = []
    pins = pins or {}
    for ref in (r for r in refs if not only_pinned or r.name in pins):
        sha = pins.get(ref.name)
        try:
            project = await load_project(
                ref.name, ref.home, runner.remote_url, settings.pinned_dir, factory, sha=sha, settings=settings
            )
        except (WorkflowLoadError, RunnerError) as exc:
            log.error("workflow_load_failed", project=ref.name, error=str(exc))  # noqa: TRY400 - the message is enough
            if refused is not None:
                home_sha, sandbox = getattr(exc, "home_sha", None), getattr(exc, "sandbox", None)
                fails_check = isinstance(exc, IncompatibleProjectError)
                refused.append(Refused(ref.name, str(exc), home_sha, sandbox, incompatible=fails_check))
            continue
        if not project.workflows:
            log.warning("no_workflows", project=ref.name, checkout=str(project.checkout))
            continue
        _check_duplicates(loaded, project)
        loaded.append(project)
    return loaded


async def serve(settings: Settings, runner: LocalRunner, generation_id: str | None, refs: list[ProjectRef]) -> Served:
    """Load the registered projects to serve: at their heads without a generation, else at its home SHAs."""
    factory = await factory_sha()
    refused: list[Refused] = []
    if generation_id is None:
        loaded = await load_projects(settings, runner, factory, refs, refused=refused)
        return Served(loaded, current=True, refused=refused)
    directory = generations.generations_dir(settings.data_dir)
    generation = generations.read(directory, generation_id)
    if generation.factory != factory:
        msg = f"generation {generation.id} is factory {generation.factory}, but this worker runs {factory}"
        raise GenerationMismatchError(msg)
    latest = generations.newest(directory)
    current = latest is not None and latest.id == generation.id
    if not current:  # an older generation never had the projects it did not record
        for ref in refs:
            if ref.name not in generation.projects:
                log.info("project_not_in_generation", project=ref.name, generation=generation.id)
    projects = await load_projects(
        settings, runner, factory, refs, generation.projects, only_pinned=not current, refused=refused
    )
    _record(directory, generation, projects, refused if current else None)
    homes = {ref.name: ref.home for ref in refs}
    draining = await _load_draining(settings, runner, factory, generation, projects, homes=homes)
    log.info("generation_loaded", generation=generation.id, current=current, projects=[p.project for p in projects])
    return Served(projects, current=current, refused=refused, draining=draining, generation=generation.id)


async def _load_draining(  # noqa: PLR0913
    settings: Settings,
    runner: LocalRunner,
    factory: str,
    generation: Generation,
    loaded: list[ProjectWorkflows],
    *,
    homes: dict[str, str],
) -> list[ProjectWorkflows]:
    """Load each version the generation recorded as draining; one that fails or is served already is skipped."""
    found: list[ProjectWorkflows] = []
    for project, shas in sorted(generation.draining.items()):
        for sha in sorted(shas):
            if project not in homes:
                continue
            try:
                version = await load_project(
                    project, homes[project], runner.remote_url, settings.pinned_dir, factory, sha=sha, settings=settings
                )
            except (WorkflowLoadError, RunnerError) as exc:
                log.error("draining_version_load_failed", project=project, home_sha=sha, error=str(exc))  # noqa: TRY400
                continue
            if all(v.version != version.version for v in (*loaded, *found)):
                found.append(version)
    return found


def still_newest(settings: Settings, served: Served) -> bool:
    """
    Return whether the worker still makes its versions current: no generation, or one no newer generation followed.

    Asked each config round, so only the newest generation's worker polls the projects' `.fact/`; an unreadable
    generations folder counts as not newest for that round, which then only drains.
    """
    if not served.current or served.generation is None:
        return served.current
    try:
        latest = generations.newest(generations.generations_dir(settings.data_dir))
    except (OSError, ValueError) as exc:
        log.warning("generations_unreadable", error=str(exc))
        return False
    return latest is not None and latest.id == served.generation


def record_replaced(
    settings: Settings, generation_id: str | None, old: ProjectWorkflows | None, new: ProjectWorkflows
) -> None:
    """
    Record `new` as the project's version and `old` as draining, so a restart serves both.

    Without `old` (the project had no current version: refused at start), `new` is its first, and the project is no
    longer recorded as incompatible.
    """
    if generation_id is None:
        return
    directory = generations.generations_dir(settings.data_dir)
    generation = generations.read(directory, generation_id)
    draining = {sha: c for sha, c in generation.draining.get(new.project, {}).items() if c != new.config_version}
    draining.pop(new.home_sha, None)
    if old is not None:
        draining[old.home_sha] = old.config_version
    all_draining = {p: s for p, s in generation.draining.items() if p != new.project}
    if draining:
        all_draining[new.project] = draining
    updated = replace(
        generation,
        projects={**generation.projects, new.project: new.home_sha},
        configs={**generation.configs, new.project: new.config_version},
        draining=all_draining,
        incompatible={p: why for p, why in generation.incompatible.items() if p != new.project},
    )
    generations.write(directory, updated)


def record_drained(settings: Settings, generation_id: str | None, version: ProjectWorkflows) -> None:
    """Forget a draining version once no run is pinned to it."""
    if generation_id is None:
        return
    directory = generations.generations_dir(settings.data_dir)
    generation = generations.read(directory, generation_id)
    shas = {sha: c for sha, c in generation.draining.get(version.project, {}).items() if c != version.config_version}
    draining = {p: s for p, s in generation.draining.items() if p != version.project}
    if shas:
        draining[version.project] = shas
    if draining != generation.draining:
        generations.write(directory, replace(generation, draining=draining))


def _record(
    directory: Path, generation: Generation, projects: list[ProjectWorkflows], refused: list[Refused] | None
) -> None:
    """
    Record the home SHA of each project loaded for the first time, so every later start loads the same one.

    With it goes its config version, which makes the version's build id (`Generation.versions`). The newest generation
    (given `refused`) also records the projects it refused as incompatible, as of this start, for the API to hold.
    """
    added = {p.project: p.home_sha for p in projects if p.project not in generation.projects}
    configs = {p.project: p.config_version for p in projects if generation.configs.get(p.project) != p.config_version}
    incompatible = generation.incompatible
    if refused is not None:
        incompatible = {r.project: r.error for r in refused if r.incompatible}
    if added or configs or incompatible != generation.incompatible:
        updated = replace(
            generation,
            projects={**generation.projects, **added},
            configs={**generation.configs, **configs},
            incompatible=incompatible,
        )
        generations.write(directory, updated)


async def make_current(client: Client, served: Served) -> None:
    """Make every served version current, unless an older generation is served: it only serves its pinned runs."""
    if not served.current:
        return
    for project in served.projects:
        await set_current_version(client, project)  # failing here beats runs that never start


def _refusal_key(item: Refused) -> str:
    """Key a refusal by its version, not its message: a failed build's output differs at every attempt."""
    if item.home_sha is None:  # refused before its SHA was known (the home unreachable): the message is all there is
        return f"version_refused:{item.project}:{hashlib.sha256(item.error.encode()).hexdigest()[:16]}"
    return f"version_refused:{item.project}:{item.home_sha}:{item.sandbox or ''}"


async def notify_refused(http: httpx.AsyncClient, api_url: str, refused: list[Refused]) -> None:
    """Best effort: one `error` notification per refused version (and sandbox), so a restart does not repeat it."""
    for item in refused:
        key = _refusal_key(item)
        body = {
            "kind": NotificationKind.ERROR.value,
            "project": item.project,
            "title": f"Project {item.project}: the worker refused its version"[:300],
            "body": item.error,
            "dedupe_key": key,
        }
        try:
            response = await http.post(f"{api_url.rstrip('/')}/api/v1/notifications", json=body)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            log.warning("refusal_not_notified", project=item.project, error=str(exc))
