"""
`fact cleanup` and `fact reset` in Docker: the sandbox images, run containers and volumes fact made, and nothing else.

What is fact's goes by its names and labels (`fact.core.sandboxes`): an image labeled `fact.sandbox=true` and tagged
`fact-sandbox/...` (another name for the same image is someone's and stays; an untagged one may be an image someone
built `FROM` a sandbox, which inherits every label, so it stays too), a container `fact-run-<run_id>` or labeled
`fact.run`, a volume `fact-ws-<run_id>` or labeled `fact.run`, a tools volume `fact-tools-...` or labeled `fact.tools`, a
repository cache volume (`fact-repos-...`) labeled `fact.repos=true`, by its label alone.
Anything else in Docker is never touched.

- `fact cleanup` removes the containers and volumes of the runs whose files it removes (every ended run, or those
  that ended before `--older-than`'s cutoff); a run that is open, or that the database does not know, keeps its
  sandbox. Then the sandbox images, harness and betterleaks volumes no remaining version uses, by the rules
  `fact.cli.sandbox_versions` shares with a runner's own cleanup: the versions that stay are the kept factory pins
  and this checkout, their project versions the kept project pins. An image's tag covers the stock image of this
  checkout or of a remaining factory pin it builds on (`sandbox_tags`). Docker's build cache is not
  pruned: its records carry no label, and `docker builder prune` would also remove the cache of builds that are not
  fact's. Then every repository cache volume no container mounts and no open run can use (`_clean_repos`); the next
  run fills a removed one again, so removing one costs that run time only.
- `fact reset` removes every one of them, every tools and repository cache volume included.

With Docker not running (or not installed) the sandbox part is skipped, said so, and the rest of the command goes on.
"""

from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass

from fact.cli.removal import Report
from fact.cli.sandbox_docker import Container, DockerCli, DockerError, Image, Volume
from fact.cli.sandbox_tags import named_tags
from fact.cli.sandbox_versions import (
    betterleaks_versions,
    clean_betterleaks,
    clean_harness,
    clean_images,
    docker_action,
    factory_shas,
    remove_images,
)
from fact.core.factory_sha import factory_sha
from fact.core.pools import pool_key, pool_slug
from fact.core.sandboxes import (
    BETTERLEAKS_VOLUME_PREFIX,
    HARNESS_VOLUME_PREFIX,
    REPOS_VOLUME_PREFIX,
)
from fact.core.settings import Settings

SKIPPED = "sandbox cleanup skipped: Docker is not available"


@dataclass(frozen=True)
class Found:
    containers: list[Container]
    volumes: list[Volume]
    images: list[Image]
    others: list[Container]  # not fact's: never removed, but an image one uses stays
    harness: list[Volume]  # `fact-harness` installed at a factory SHA (`fact-tools-harness-<sha>`)
    betterleaks: list[Volume]  # the pinned betterleaks (`fact-tools-betterleaks-<version>-<platform>`)
    tools: list[Volume]  # every tools volume, those two and any other (`fact.tools`)
    repos: list[Volume]  # every repository cache volume (`fact.repos=true`)


def find_sandboxes(docker: DockerCli, report: Report) -> Found | None:
    """Fact's containers, volumes and images; None (and a note) when Docker cannot be asked."""
    try:
        docker.check()
        containers = docker.containers()
        volumes = docker.volumes()
        return Found(
            [c for c in containers if c.run_id is not None],
            [v for v in volumes if v.run_id is not None],
            [i for i in docker.images() if i.is_facts],
            [c for c in containers if c.run_id is None],
            [v for v in volumes if v.name.startswith(HARNESS_VOLUME_PREFIX)],
            [v for v in volumes if v.name.startswith(BETTERLEAKS_VOLUME_PREFIX)],
            [v for v in volumes if v.is_tools and v.run_id is None],
            [v for v in volumes if v.is_repos and v.run_id is None],
        )
    except DockerError as exc:
        report.note(f"{SKIPPED} ({exc})")
        return None


def _clean_repos(
    report: Report, docker: DockerCli, volumes: Iterable[Volume], open_projects: Callable[[], Collection[str]]
) -> None:
    """
    Remove each repository cache volume no container mounts and no open run can use; the next run fills it again.

    Mounts are listed once the ended runs' containers are gone, so a cache only they mounted goes too. A run's cache
    is unmounted from its refresh to its container's start, so each cache of a project with an open run stays.
    """
    volumes = list(volumes)
    if not volumes:
        return
    try:
        mounted = docker.mounted_volumes()
    except DockerError as exc:
        report.keep("repository cache volumes", f"the volumes containers mount cannot be listed ({exc})")
        return
    busy = tuple(f"{REPOS_VOLUME_PREFIX}{pool_slug(pool_key(project, ''))}" for project in open_projects())
    for volume in volumes:
        label = f"repository cache volume {volume.name}"
        if volume.name in mounted:
            report.keep(label, "a container mounts it")
        elif volume.name.startswith(busy):
            report.keep(label, "a run of its project is open and may use it")
        else:
            why = "no container mounts it and no open run uses it: the next run fills it again"
            report.remove(label, why, docker_action(lambda n=volume.name: docker.remove_volume(n)))


def remove_runs(
    report: Report, docker: DockerCli, found: Found, decide: Callable[[str], str | None]
) -> list[Container]:
    """Remove each container and volume `decide` gives a reason for (else keep it); return the containers left."""
    left = []
    for container in found.containers:
        why = decide(container.run_id or "")
        label = f"container {container.name}"
        if why is None:
            report.keep(label, f"run {container.run_id} is open, or ended after the cutoff, or unknown")
            left.append(container)
        elif not report.remove(label, why, docker_action(lambda n=container.name: docker.remove_container(n))):
            left.append(container)
    for volume in found.volumes:
        why = decide(volume.run_id or "")
        label = f"volume {volume.name}"
        if why is None:
            report.keep(label, f"run {volume.run_id} is open, or ended after the cutoff, or unknown")
        else:
            report.remove(label, why, docker_action(lambda n=volume.name: docker.remove_volume(n)))
    return left


def clean_sandboxes(
    settings: Settings,
    report: Report,
    docker: DockerCli,
    ended: dict[str, str],
    open_projects: Callable[[], Collection[str]] = frozenset,
) -> None:
    """
    `fact cleanup`'s sandbox part, after the pins and runs' files are cleaned (`report` says which pins went).

    `ended` maps each run whose files went (`fact.cli.retention.clean_ended_runs`) to why its sandbox goes;
    `open_projects` names the projects with an open run (`fact.cli.retention.open_projects`), whose caches stay.
    """
    found = find_sandboxes(docker, report)
    if found is None:
        return
    containers = remove_runs(report, docker, found, ended.get)
    clean_harness(report, docker, found.harness, factory_shas(settings, report, factory_sha()))
    if found.betterleaks:
        clean_betterleaks(report, docker, found.betterleaks, betterleaks_versions(settings, report))
    _clean_repos(report, docker, found.repos, open_projects)
    clean_images(report, docker, found.images, named_tags(settings, report), [*containers, *found.others])


def reset_sandboxes(report: Report, docker: DockerCli) -> None:
    """`fact reset`'s sandbox part: every container, volume (tools and repository cache volumes too) and image fact made."""
    found = find_sandboxes(docker, report)
    if found is None:
        return
    left = remove_runs(report, docker, found, lambda _run: "`uv run fact reset` removes every sandbox")
    for volume in found.tools:
        why = "`uv run fact reset` removes every tools volume"
        report.remove(f"tools volume {volume.name}", why, docker_action(lambda n=volume.name: docker.remove_volume(n)))
    for volume in found.repos:
        why = "`uv run fact reset` removes every repository cache"
        what = f"repository cache volume {volume.name}"
        report.remove(what, why, docker_action(lambda n=volume.name: docker.remove_volume(n)))
    remove_images(
        report,
        docker,
        ((i, "`uv run fact reset` removes every sandbox") for i in found.images),
        [*left, *found.others],
    )
