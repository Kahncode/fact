"""
What a worker generation (`fact.core.generations`) records as its projects' versions change while it runs.

A swapped version is recorded as the project's version and the old one as `draining` (`config_versions.py`), so a
restart serves both; a drained version and a project the registry no longer lists are forgotten. Without a
generation (`generation_id` None) nothing is recorded. A version extending a repository base also records that base's
SHA by its config version (`Generation.bases`), kept while the version is. What a generation's first start loads is recorded by
`fact.worker.generation.serve`.
"""

from dataclasses import replace

from fact.core import generations
from fact.core.settings import Settings
from fact.worker.loader import ProjectWorkflows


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
        bases={**generation.bases, **_based(old), **_based(new)},
    )
    generations.write(directory, updated.in_use())


def record_builtin(settings: Settings, generation_id: str | None, version: ProjectWorkflows) -> None:
    """Record that fact's built-in workflows are served for the project, so the generation runs while a run needs them."""
    if generation_id is None:
        return
    directory = generations.generations_dir(settings.data_dir)
    generation = generations.read(directory, generation_id)
    if generation.builtins.get(version.project) != version.config_version:
        builtins = {**generation.builtins, version.project: version.config_version}
        generations.write(directory, replace(generation, builtins=builtins))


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
        generations.write(directory, replace(generation, draining=draining).in_use())


def record_dropped(settings: Settings, generation_id: str | None, project: str) -> None:
    """Forget a project the registry no longer lists: its home SHA, config version, draining and built-in versions, refusal."""
    if generation_id is None:
        return
    directory = generations.generations_dir(settings.data_dir)
    generation = generations.read(directory, generation_id)
    updated = replace(
        generation,
        projects={p: sha for p, sha in generation.projects.items() if p != project},
        configs={p: c for p, c in generation.configs.items() if p != project},
        draining={p: s for p, s in generation.draining.items() if p != project},
        incompatible={p: why for p, why in generation.incompatible.items() if p != project},
        builtins={p: c for p, c in generation.builtins.items() if p != project},
    )
    if updated != generation:
        generations.write(directory, updated.in_use())


def _based(version: ProjectWorkflows | None) -> dict[str, str]:
    """Return the version's config version to the SHA of its repository base, so a restart loads it on that base."""
    if version is None or version.base is None or version.base.pinned_sha is None:
        return {}
    return {version.config_version: version.base.pinned_sha}
