"""
What loading a version checks for each pool it is served on (`loader.load_checkout`): its sandboxes and its chats' secrets.

A project's runs use all its pools, so a runner serves a version on every pool of its project it serves, each run as
its entry says (`runner.pools`). A version one of those pools could not run is refused on that runner, naming the pool.
"""

from collections.abc import Mapping, Sequence
from functools import partial
from pathlib import Path

from fact.core.pools import RunnerPoolSettings
from fact.core.runner_home import held_login
from fact.core.runner_settings import RunnerPool
from fact.core.settings import Settings
from fact.sdk.base import FactWorkflow
from fact.worker.secrets import MACHINE_LOGINS, missing_choice_secrets, runner_secrets
from fact.worker.version_checks import check_sandbox_args, sandbox_images, sandbox_names


def pool_entries(declared: Sequence[RunnerPoolSettings], settings: Settings) -> list[RunnerPool]:
    """
    Return how this runner runs each pool of the project it serves, the highest priority first.

    With no entry for one (a bare `--pool` of the worker): a default entry for the project's first pool.
    """
    own = [entry for pool in declared if (entry := settings.runner.entry(pool.name)) is not None]
    return own or [RunnerPool(pool=declared[0].name)]


def served_first(
    declared: Sequence[RunnerPoolSettings], entries: Sequence[RunnerPool]
) -> tuple[RunnerPoolSettings, RunnerPool | None]:
    """Return the pool a version is loaded for, and how it runs: the highest priority one served here, else declared."""
    by_key = {entry.pool: entry for entry in entries}
    pool = next((pool for pool in declared if pool.name in by_key), declared[0])
    return pool, by_key.get(pool.name)


async def pool_images(  # noqa: PLR0913 - options are keyword-only
    project: str,
    checkout: Path,
    default_sandbox: str | None,
    workflows: tuple[type[FactWorkflow], ...],
    *,
    declared: Sequence[RunnerPoolSettings],
    entries: Sequence[RunnerPool],
) -> Mapping[str, str]:
    """
    Check the version's sandboxes on each `docker` pool served here, and on its `github` ones; build them for the former.

    A `github` pool's job builds its images itself, from the home SHA, and runs its container as a default entry does.
    """
    docker = [entry for entry in entries if entry.type == "docker"]
    github = [RunnerPool(pool=pool.name) for pool in declared if pool.runner_workflow is not None]
    if not docker and not github:
        return {}
    names = sandbox_names(project, checkout, default_sandbox, workflows)
    for entry in [*docker, *github]:
        check_sandbox_args(project, workflows, entry)
    return await sandbox_images(project, checkout, names) if docker else {}


def pool_choices_missing(
    workflows: Sequence[type[FactWorkflow]], entries: Sequence[RunnerPool], job: Mapping[str, str] | None
) -> tuple[str, ...]:
    """
    Return the secrets the chats' choices need that a pool served here lacks, sorted; names only.

    `job`: a GitHub runners job's own secrets, read alone (it serves its run, on no pool of this machine).
    """
    if job is not None:
        supplied = [(job, MACHINE_LOGINS)]
    else:
        supplied = [(runner_secrets(entry.pool), partial(held_login, entry.pool)) for entry in entries]
    return tuple(sorted({n for held, logins in supplied for n in missing_choice_secrets(workflows, held, logins)}))
