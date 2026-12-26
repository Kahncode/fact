"""
An installed runner removes the sandboxes nobody uses any more: held by no run going on here, and idle for `IDLE`.

A failed run, or one that needs a person, keeps its container and volume for inspection (`docs/spec/operations.md`, What
is kept and what is cleaned up). The runner decides alone, with no call to the API: the runs going on are those holding
its slots (`<data_dir>/run/slots/`, written before a run's container is made and freed at its teardown or once its
workflow is closed, `fact.worker.slots`). When a slots file cannot be read, everything stays.

Only what carries fact's own label goes: `fact.run` (a run's container, its cache container and its volume) and
`fact.light` (a pool's shared light container and its volume, held by the runs whose session folders it has). Idle counts
from the container's last state change, a shared one's also from its last session, and a volume's without a container
from when it was made. A shared one goes under its lock, so no session starts in it meanwhile.
"""

import json
from collections import defaultdict
from collections.abc import Collection
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from fact.cli.removal import Report
from fact.cli.sandbox_docker import DockerCli, DockerError, LabeledContainer, Volume
from fact.cli.sandbox_versions import docker_action
from fact.core.light_sandbox import last_used, lock_file, used_file
from fact.core.runner_home import SLOTS_SUBDIR, SOURCE_OWNER
from fact.core.settings import Settings
from filelock import FileLock, Timeout

IDLE = timedelta(days=3)  # long enough to look into a failure, short enough that a busy runner's disk does not fill


@dataclass
class Sandbox:
    """What one run, or one shared light container, has in Docker."""

    containers: list[LabeledContainer] = field(default_factory=list)
    volumes: list[Volume] = field(default_factory=list)


def held_runs(settings: Settings, generations: Collection[str]) -> set[str]:
    """Return the runs holding a slot of one of `generations`, or of a runner of none; raise when a file is unreadable."""
    folder = settings.data_dir / SLOTS_SUBDIR
    held: set[str] = set()
    for owner in (*generations, SOURCE_OWNER):
        for path in folder.glob(f"{owner}-*.json"):
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                msg = f"{path} holds no slots"
                raise ValueError(msg)  # noqa: TRY004 - as any file that does not read
            held |= set(data)
    return held


def clean_kept_sandboxes(
    settings: Settings, report: Report, docker: DockerCli, generations: Collection[str], now: float
) -> None:
    """Remove each run's and shared light sandbox no run of `generations` holds, idle for `IDLE` at `now` (epoch)."""
    limit = datetime.fromtimestamp(now, UTC) - IDLE
    try:
        runs, lights = _sandboxes(docker)
        held = held_runs(settings, generations)  # after the listing: a run holds its slot before it has a container
        idle_runs = {i: since for i, since in _idle(docker, runs, limit).items() if i not in held}
        idle_lights = _idle(docker, lights, limit)
    except (DockerError, OSError, ValueError) as exc:
        report.note(f"kept sandboxes not cleaned ({exc}); the next pass tries again")
        return
    if not idle_runs and not idle_lights:
        return
    remover = _Remover(report, docker)
    for run_id, since in idle_runs.items():
        remover.remove(runs[run_id], since)
    for name, since in idle_lights.items():
        _clean_light(settings, remover, name, lights[name], since, held=held, limit=limit)


def _sandboxes(docker: DockerCli) -> tuple[dict[str, Sandbox], dict[str, Sandbox]]:
    """Return what carries fact's labels: by run, and by shared light container (its volume is named as it)."""
    runs: dict[str, Sandbox] = defaultdict(Sandbox)
    lights: dict[str, Sandbox] = defaultdict(Sandbox)
    for container in docker.labeled_containers():
        sandbox = runs[container.run_label] if container.run_label else lights[container.name]
        sandbox.containers.append(container)
    for volume in docker.volumes():
        if volume.run_label:
            runs[volume.run_label].volumes.append(volume)
        elif volume.light_label:
            lights[volume.name].volumes.append(volume)
    return dict(runs), dict(lights)


def _idle(docker: DockerCli, sandboxes: dict[str, Sandbox], limit: datetime) -> dict[str, datetime]:
    """Return the sandboxes whose last change is `limit` or before, each with when it was."""
    alone = [v.name for s in sandboxes.values() if not s.containers for v in s.volumes]
    made = docker.volumes_created(alone)
    since = {
        key: max([c.changed for c in s.containers] or [made[v.name] for v in s.volumes]) for key, s in sandboxes.items()
    }
    return {key: at for key, at in since.items() if at <= limit}


class _Remover:
    """Removes sandboxes, saying what each part freed; the sizes are asked once, when the first one goes."""

    def __init__(self, report: Report, docker: DockerCli) -> None:
        self._report, self.docker = report, docker
        self._sizes: dict[str, str] | None = None

    def _size(self, name: str) -> str:
        if self._sizes is None:
            try:
                self._sizes = self.docker.sizes()
            except DockerError:  # it only informs: the removal goes on
                self._sizes = {}
        return self._sizes.get(name, "an unknown size")

    def remove(self, sandbox: Sandbox, since: datetime) -> bool:
        """Remove its containers, then its volumes once those are gone; return whether all went."""
        why = f"no run on this runner holds it, idle since {since.astimezone(UTC):%Y-%m-%d %H:%M} UTC"
        docker = self.docker
        parts = [(f"container {c.name}", c.name, docker.remove_container) for c in sandbox.containers]
        parts += [(f"volume {v.name}", v.name, docker.remove_volume) for v in sandbox.volumes]
        return all(
            self._report.remove(
                label, f"{why}, freeing {self._size(name)}", docker_action(lambda r=remove, n=name: r(n))
            )
            for label, name, remove in parts
        )

    def keep(self, name: str, why: str) -> None:
        self._report.note(f"shared light container {name} kept: {why}")


def _clean_light(  # noqa: PLR0913 - the container, and what decides whether it goes
    settings: Settings,
    remover: _Remover,
    name: str,
    sandbox: Sandbox,
    since: datetime,
    *,
    held: AbstractSet[str],
    limit: datetime,
) -> None:
    """Remove a shared light container no session used since `limit` and that has no held run's session folder."""
    root = settings.workspaces_dir
    try:
        with FileLock(lock_file(root, name), timeout=0):
            used = last_used(root, name)  # under the lock: a session starting marks it used first
            if used is not None and used > limit.timestamp():
                return
            if held.isdisjoint(_sessions(remover.docker, sandbox)) and remover.remove(sandbox, since):
                used_file(root, name).unlink(missing_ok=True)
    except Timeout:
        return  # a session is starting in it, or its runner is stopping it
    except (DockerError, OSError) as exc:
        remover.keep(name, f"its sessions cannot be checked ({exc})")


def _sessions(docker: DockerCli, sandbox: Sandbox) -> list[str]:
    """Return the runs with a session folder in a shared light container; none without a container."""
    return [
        folder
        for c in sandbox.containers
        for folder in (docker.sessions(c.name) if c.running else docker.stored_sessions(c.name))
    ]
