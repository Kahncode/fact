"""
The projects a runner serves: every registered project at its head, or a worker generation's recorded home SHAs.

The registered projects come from the project registry (`fact.worker.registry`, the API's), never from `fact.yaml`.

`python -m fact.worker --generation <id>` serves generation `<id>` (`fact.core.generations`): each project is loaded
at the home SHA the record holds. A project the record does not hold yet is loaded at its head and recorded, but only
by the newest generation; an older one skips it, since it never had it. Only the newest generation makes its versions
current, so an older one started again (after a reboot, say) serves its pinned runs and takes no new ones.
A project version that fails to load (its workflows, its config, a `fact` range that excludes this fact version, a
home another project shares, or, on a runner, its sandbox images) is refused (`load_errors.Refused`, classified by
where its fix is made): logged, skipped and, once the worker reaches the API, reported in an `error` notification;
every other project keeps running. The newest generation records the projects a commit refused (`project` and
`factory` refusals: a version that fails `fact.sdk.check`, its range included), and the API holds their tasks (`fact.core.generations.refused_incompatible`), as it does those whose
`.fact/project.yaml` in its own checkout excludes this fact version (`fact.core.project_config.incompatible`).
A generation also serves the versions its worker replaced while running and recorded as `draining`
(`config_versions.py`): each is loaded at its home SHA, never made current, and served until no run is pinned to it.
"""

from dataclasses import dataclass, field, replace
from pathlib import Path

from fact.core import generations
from fact.core.generations import Generation
from fact.core.logging import get_logger
from fact.core.refusals import RefusalClass
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.worker.bases import Bases
from fact.worker.deployments import set_current_version
from fact.worker.load_errors import Refused, WorkflowLoadError, refused_of
from fact.worker.loader import ProjectWorkflows, factory_sha, load_project
from fact.worker.namespaces import TemporalClients
from fact.worker.runners import LocalRunner, RunnerError

log = get_logger(__name__)


class DuplicateVersionError(WorkflowLoadError):
    """Two registered projects share a build id (one home): the factory's registry to fix, a `factory` refusal."""

    default_class = RefusalClass.FACTORY


class GenerationMismatchError(RuntimeError):
    """The worker runs from another factory checkout than its generation's pin."""


@dataclass(frozen=True)
class Served:
    projects: list[ProjectWorkflows]
    current: bool  # makes its versions current: no generation, or the newest one
    refused: list[Refused] = field(default_factory=list)
    draining: list[ProjectWorkflows] = field(default_factory=list)  # replaced versions runs are still pinned to
    generation: str | None = None  # the generation served, if any


def check_duplicates(loaded: list[ProjectWorkflows], project: ProjectWorkflows) -> None:
    """
    Refuse `project` when a loaded one shares its home (or its build id: one process polls a queue once per build id).

    By home, not only build id: when a shared home's `.fact/` moves, the twin's new build id differs from the served
    project's old one, and whichever a round checks first would otherwise take the home.
    """

    def shares(p: ProjectWorkflows) -> bool:
        same = p.version == project.version or p.home.lower() == project.home.lower()
        return p.project != project.project and same

    clash = next((p for p in loaded if shares(p)), None)
    if clash is not None:
        msg = (
            f"projects {clash.project!r} and {project.project!r} share the home {project.home} (build id "
            f"{project.version}): {project.project!r} is not served; delete one of them from the factory"
        )
        raise DuplicateVersionError(msg, home_sha=project.home_sha, cause="shared_home", subject=project.home)


async def _load(  # noqa: PLR0913 - options are keyword-only
    settings: Settings,
    runner: LocalRunner,
    factory: str,
    what: tuple[str, str, str | None],
    *,
    bases: Bases | None = None,
    base_sha: str | None = None,
) -> ProjectWorkflows:
    """
    Load (project, home, SHA or None for its head), its sandbox images built.

    `base_sha`: the SHA of its repository base the generation recorded for it, so it loads on the same base.
    """
    (project, home, sha), url, pinned = what, runner.remote_url, settings.pinned_dir
    options = {"settings": settings, "bases": bases, "base_sha": base_sha}
    return await load_project(project, home, url, pinned, factory, sha=sha, **options)


async def load_projects(  # noqa: PLR0913 - options are keyword-only
    settings: Settings,
    runner: LocalRunner,
    factory: str,
    refs: list[ProjectRef],
    pins: dict[str, str] | None = None,
    *,
    only_pinned: bool = False,
    refused: list[Refused] | None = None,
    bases: tuple[Bases | None, dict[str, str]] = (None, {}),
) -> list[ProjectWorkflows]:
    """
    Load every registered project (`refs`), at `pins[name]` when given, else at its head; a failing one is skipped.

    With `only_pinned`, the projects `pins` does not name are skipped. Each failing one is appended to `refused`,
    classified by where its fix is made; `bases`: what resolves the projects' bases, and the SHA of each one's base the
    generation recorded (by project); a project sharing a loaded one's home (and build id) is a `factory` one
    (`check_duplicates`).
    """
    loaded: list[ProjectWorkflows] = []
    pins = pins or {}
    for ref in (r for r in refs if not only_pinned or r.name in pins):
        sha = pins.get(ref.name)
        try:
            what = (ref.name, ref.home, sha)
            base_sha = bases[1].get(ref.name)
            project = await _load(settings, runner, factory, what, bases=bases[0], base_sha=base_sha)
            check_duplicates(loaded, project)
        except (WorkflowLoadError, RunnerError, OSError) as exc:
            log.error("workflow_load_failed", project=ref.name, error=str(exc))  # noqa: TRY400 - the message is enough
            if refused is not None:
                refused.append(refused_of(ref.name, exc, sha))
            continue
        if not project.workflows:
            log.warning("no_workflows", project=ref.name, checkout=str(project.checkout))
            continue
        loaded.append(project)
    return loaded


async def serve(
    settings: Settings,
    runner: LocalRunner,
    generation_id: str | None,
    refs: list[ProjectRef],
    *,
    bases: Bases | None = None,
) -> Served:
    """
    Load the registered projects to serve: at their heads without a generation, else at its home SHAs.

    Its versions' sandbox images are built (`loader.load_project`), and the home SHAs a generation's first start loads
    are recorded.
    """
    factory = await factory_sha()
    refused: list[Refused] = []
    if generation_id is None:
        loaded = await load_projects(settings, runner, factory, refs, refused=refused, bases=(bases, {}))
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
    pins = generation.projects
    recorded = {p: generation.bases[c] for p, c in generation.configs.items() if c in generation.bases}
    projects = await load_projects(
        settings,
        runner,
        factory,
        refs,
        pins,
        only_pinned=not current,
        refused=refused,
        bases=(bases, recorded),
    )
    _record(directory, generation, projects, refused if current else None, {ref.name for ref in refs})
    homes = {ref.name: ref.home for ref in refs}
    draining = await _load_draining(settings, runner, factory, generation, projects, homes=homes, bases=bases)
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
    bases: Bases | None = None,
) -> list[ProjectWorkflows]:
    """Load each version the generation recorded as draining (on its recorded base); one failing or served is skipped."""
    found: list[ProjectWorkflows] = []
    for project, shas in sorted(generation.draining.items()):
        for sha in sorted(shas):
            if project not in homes:
                continue
            what, base_sha = (project, homes[project], sha), generation.bases.get(shas[sha])
            try:
                version = await _load(settings, runner, factory, what, bases=bases, base_sha=base_sha)
            except (WorkflowLoadError, RunnerError, OSError) as exc:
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


def _record(
    directory: Path,
    generation: Generation,
    projects: list[ProjectWorkflows],
    refused: list[Refused] | None,
    names: set[str],
) -> None:
    """
    Record the home SHA of each project loaded for the first time, so every later start loads the same one.

    With it goes its config version, which makes the version's build id (`Generation.versions`). The newest generation
    (given `refused`) also records the projects it refused as incompatible, as of this start, for the API to hold.
    `names` are the projects this start loads: another's refusal (its pool left meanwhile) stays recorded.
    """
    added = {p.project: p.home_sha for p in projects if p.project not in generation.projects}
    configs = {p.project: p.config_version for p in projects if generation.configs.get(p.project) != p.config_version}
    based = {p.config_version: p.base.sha for p in projects if p.base is not None and p.base.pinned_sha is not None}
    incompatible = generation.incompatible
    if refused is not None:
        kept = {p: why for p, why in generation.incompatible.items() if p not in names}
        incompatible = kept | {r.project: r.error for r in refused if r.incompatible and r.project is not None}
    bases = {**generation.bases, **based}
    if added or configs or incompatible != generation.incompatible or bases != generation.bases:
        updated = replace(
            generation,
            projects={**generation.projects, **added},
            configs={**generation.configs, **configs},
            incompatible=incompatible,
            bases=bases,
        )
        generations.write(directory, updated.in_use())


async def make_current(clients: TemporalClients, served: Served) -> None:
    """Make every served version current, in its namespace, unless an older generation is served (it only drains)."""
    if not served.current:
        return
    for project in served.projects:
        await set_current_version(clients.of(project.project), project)  # failing here beats runs that never start
