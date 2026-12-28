"""
What drained versions and ended runs leave on a runner's machine, which its supervisor removes.

`docs/spec/upgrades.md`, What a drained version leaves. A pass (`sweep`, run in the background by
`fact.cli.drained_cleanup`) reads no database: what stays is what the remaining generation records name (their
factory SHAs, home SHAs and draining versions), the current version (`versions/current`, `pinned/current`: a checkout
`fact use` made current is never removed), the version this supervisor runs from, and what a live process runs. Each
part shares its rules with `fact cleanup`:

- the drained versions' code: an installed runner's venvs (`versions/<sha>`), a checkout's factory
  pins (`fact.cli.cleanup_pins`, then `git worktree prune` in the repository they are worktrees of);
- their project versions' checkouts (`pinned/projects/<project>/<sha>`, `fact.cli.cleanup_pins`);
- the logs of the generations that are gone (`fact.cli.cleanup_logs`);
- what uv's cache holds for the commits no installed version is (`fact.cli.version_cache`);
- in Docker: the workspaces of runs that ended over 7 days ago (`fact.cli.ended_workspaces`), an installed runner's
  sandboxes idle 3 days that no run holds (`fact.cli.kept_sandboxes`), then the harness and betterleaks volumes and
  sandbox images no remaining version uses (`fact.cli.sandbox_versions`), and last, where Docker is rootless, the old
  build cache (`fact.cli.build_cache`).

A version, pin or checkout no record names yet is kept while it is recent (`cleanup_pins.ORPHAN_GRACE_S`): a version
being installed, or prepared again for a rollback, is touched, so it is never taken for a drained one. A sandbox image
built within that time is kept too, for another factory on this machine that may be loading it. Every removal renames
first, so what a pass cut short is never taken for a version, and a removal that fails (a file in use on Windows) is
logged and tried again at the next pass. With Docker not running, the Docker part waits for a later pass.
"""

import re
import time
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import httpx
from fact.cli import sandbox_docker, version_venvs
from fact.cli.api_client import HTTP_TIMEOUT_S
from fact.cli.build_cache import prune_build_cache
from fact.cli.cleanup_logs import clean_logs
from fact.cli.cleanup_pins import ORPHAN_GRACE_S, Decision, State, recent, sweep_pins
from fact.cli.drainage import CannotTell
from fact.cli.ended_workspaces import AskEnded, asker, clean_ended_workspaces
from fact.cli.kept_sandboxes import clean_kept_sandboxes
from fact.cli.processes import RunDir
from fact.cli.removal import Report, delete, is_trash, prune_worktrees, remove_checkout
from fact.cli.sandbox_cleanup import find_sandboxes
from fact.cli.sandbox_docker import DockerCli, DockerError
from fact.cli.sandbox_tags import STOCK_IN_CHECKOUT, tags_on
from fact.cli.sandbox_versions import (
    Kept,
    betterleaks_versions,
    clean_betterleaks,
    clean_harness,
    clean_images,
    factory_shas,
    pinned_betterleaks,
)
from fact.cli.version_cache import bound_cache
from fact.core import generations, process_records
from fact.core.factory_sha import UNKNOWN
from fact.core.generations import Generation
from fact.core.pins import FACTORY_SUBDIR, SHA, current_sha
from fact.core.sandboxes import IMAGE_PREFIX, STOCK_FOLDER
from fact.core.settings import Settings

STOCK_IN_PACKAGE = Path("fact") / "core" / "stock_sandbox"  # in a package: fact's stock image's folder
PACKAGED_BETTERLEAKS = Path("fact") / "core" / "betterleaks.py"  # in a package: its pinned `VERSION`
_RECORD = re.compile(r"^\d+-(?:[0-9a-f]{12}|unknown)$")


@dataclass(frozen=True)
class Machine:
    """What a supervisor's machine holds."""

    packaged: bool  # an installed runner: each version a venv (`versions/<sha>`), no factory pin
    repo: Path | None = None  # the repository its factory pins are worktrees of
    own: str | None = None  # the version this supervisor runs from


@dataclass
class Quiet(Report):
    """A report that logs what goes and what could not, never what stays, and a note once while it repeats."""

    seen: set[str] = field(default_factory=set)

    def keep(self, what: str, why: str) -> None:  # noqa: ARG002 - what stays is not logged
        return None

    def note(self, line: str) -> None:
        if line not in self.seen:
            self.seen.add(line)
            self.echo(line)


def recorded(directory: Path) -> list[Generation]:
    """Every generation record; `GenerationError` when one cannot be read, so its versions are never taken for drained."""
    paths = sorted(directory.glob("*.json")) if directory.is_dir() else []
    return [generations.read(directory, p.stem) for p in paths if _RECORD.match(p.stem)]


def sweep(  # noqa: PLR0913
    settings: Settings, machine: Machine, report: Report, *, docker: DockerCli, ask_ended: AskEnded, now: float
) -> None:
    """Remove what no remaining version and no open run uses; `now` is the epoch time pins' ages are counted from."""
    run_dir = RunDir(settings.data_dir / "run")
    remaining = recorded(generations.generations_dir(settings.data_dir))
    own = [machine.own] if machine.own else []
    if machine.packaged:
        _clean_venvs(settings, {g.factory for g in remaining} | set(own), report, now)
    live = process_records.live_records(run_dir.path)
    state = State(
        remaining,
        current_sha(settings.pinned_dir),
        live,
        in_use=CannotTell("not asked: the sweep keeps every recorded generation"),
    )
    sweep_pins(settings, state, Decision(keep=[(g, "kept") for g in remaining]), report, now, also=own)
    if machine.repo is not None and any(r.startswith(f"pinned/{FACTORY_SUBDIR}/") for r in report.removed):
        prune_worktrees(machine.repo, report)
    clean_logs(settings, run_dir, report)
    if machine.packaged:
        bound_cache(version_venvs.cache_dir(settings), lambda: _installed(settings), report)
    held_by = [g.id for g in remaining]
    _clean_docker(settings, machine, report, docker=docker, ask=ask_ended, held_by=held_by, now=now)


def _versions(settings: Settings) -> list[Path]:
    root = version_venvs.versions_dir(settings)
    return sorted(p for p in root.iterdir() if SHA.match(p.name)) if root.is_dir() else []


def _clean_venvs(settings: Settings, keep: Collection[str], report: Report, now: float) -> None:
    """Remove each installed version no remaining generation, `versions/current` nor this supervisor runs."""
    file = version_venvs.current_file(settings)
    current = file.read_text(encoding="utf-8").strip() if file.is_file() else ""
    root = version_venvs.versions_dir(settings)
    for path in sorted(root.iterdir()) if root.is_dir() else []:
        label = f"{version_venvs.VERSIONS_SUBDIR}/{path.name}"
        if is_trash(path):
            report.remove(label, "left by an earlier cleanup", lambda p=path: delete(p))
        elif SHA.match(path.name) and path.name not in {*keep, current} and not recent(path, now):
            remove_checkout(report, path, label, f"version {path.name[:12]} is drained")


def _installed(settings: Settings) -> set[str]:
    """Return the commits installed or being installed (`.installing-<sha>`), read once the cache is listed."""
    root = version_venvs.versions_dir(settings)
    staging = {p.name.removeprefix(version_venvs.STAGING_PREFIX) for p in root.glob(f"{version_venvs.STAGING_PREFIX}*")}
    return {p.name for p in _versions(settings)} | staging


def _clean_docker(  # noqa: PLR0913
    settings: Settings,
    machine: Machine,
    report: Report,
    *,
    docker: DockerCli,
    ask: AskEnded,
    held_by: Collection[str],
    now: float,
) -> None:
    """
    Remove the ended runs' workspaces and old kept sandboxes, what no remaining version uses, and old build cache.

    `held_by`: the generations left, whose runs keep their sandboxes.
    """
    found = find_sandboxes(docker, report)
    containers = clean_ended_workspaces(settings, report, ask, docker, found)
    if found is None:
        return  # Docker is not running: the next pass removes the rest
    if machine.packaged:
        clean_kept_sandboxes(settings, report, docker, held_by, now)
    kept = _kept_by_versions(settings, machine, report)
    clean_harness(report, docker, found.harness, kept.factory)
    if found.betterleaks:
        clean_betterleaks(report, docker, found.betterleaks, kept.betterleaks)
    if kept.tags is not None and (young := _young_images(docker, report, now)) is not None:
        clean_images(report, docker, found.images, kept.tags | young, [*containers, *found.others])
    prune_build_cache(report, docker)


def _kept_by_versions(settings: Settings, machine: Machine, report: Report) -> Kept:
    """Return what the versions that stay use: an installed runner's venvs, or the factory pins and this checkout."""
    if machine.packaged:
        versions = _versions(settings)
        folders = [folder for v in versions for folder in version_venvs.site_packages(v)]
        factory = {v.name for v in versions} | ({machine.own} if machine.own else set())
        betterleaks = pinned_betterleaks((f / PACKAGED_BETTERLEAKS for f in folders), report)
        stocks = [f / STOCK_IN_PACKAGE for f in folders]
    else:
        factory = factory_shas(settings, report, machine.own or UNKNOWN)
        betterleaks = betterleaks_versions(settings, report)
        stocks = [settings.pinned_dir / FACTORY_SUBDIR / sha / STOCK_IN_CHECKOUT for sha in factory]
    # the project pins left, built on each remaining version's stock image, and this process's own
    return Kept(factory, betterleaks, tags_on(settings, report, [STOCK_FOLDER, *stocks]))


def _young_images(docker: DockerCli, report: Report, now: float) -> set[str] | None:
    """Return the sandbox images built within `ORPHAN_GRACE_S`; None (every one kept) when Docker cannot list them."""
    try:
        created = docker.created_images(IMAGE_PREFIX)
    except DockerError as exc:
        report.note(f"sandbox images kept: their creation times cannot be listed ({exc})")
        return None
    moment = datetime.fromtimestamp(now, UTC)
    return {ref for ref, at in created if (moment - at).total_seconds() < ORPHAN_GRACE_S}


def pass_of(
    settings: Settings, machine: Machine, *, headers: Callable[[], Mapping[str, str]], log: Callable[[str], None]
) -> Callable[[], None]:
    """Return one pass of this machine's cleanup, asking the API with the `headers` of then; a note repeats in no later pass."""
    seen: set[str] = set()

    def run() -> None:
        report = Quiet(dry_run=False, echo=log, seen=seen)
        with httpx.Client(base_url=settings.api_url, headers=dict(headers()), timeout=HTTP_TIMEOUT_S) as http:
            sweep(
                settings,
                machine,
                report,
                docker=sandbox_docker.default_docker(),
                ask_ended=asker(http),
                now=time.time(),
            )

    return run
