"""
`fact cleanup` and `fact reset` for the chats' sandboxes (`fact.core.light_sandbox`): shared containers and session folders.

A chat's run deletes its session folder at its end and a runner that starts removes what a crash left; this removes
anything still left, for the runs `fact.cli.retention.clean_ended_runs` names ended:

- a session folder of this machine (`<workspaces_dir>/<run_id>` holding `SESSION_MARKER`), its live processes ended
  first (`fact.core.live_sessions.end_all`);
- in Docker, a shared light container nothing uses: a stopped one (the runner stopped it, idle, or the machine
  restarted), with its volume and every folder in it; in a running one, each session folder of an ended run.

A running container stays: its runner stops it once idle, and the next cleanup removes it. `fact reset` removes every
shared light container and its volume. With Docker not running, the Docker part is skipped and said so.
"""

from collections.abc import Callable
from functools import partial
from pathlib import Path

from fact.cli.removal import Report, delete
from fact.cli.sandbox_docker import DockerCli, DockerError, LightContainer
from fact.core.light_sandbox import SESSION_MARKER
from fact.core.live_sessions import end_all
from fact.core.settings import Settings

SKIPPED = "shared light container cleanup skipped: Docker is not available"


def _call(action: Callable[[], None]) -> Callable[[], str | None]:
    """Return `action` as a removal: the Docker error it raised, or None."""

    def run() -> str | None:
        try:
            action()
        except DockerError as exc:
            return str(exc)
        return None

    return run


def clean_local_sessions(settings: Settings, report: Report, ended: dict[str, str]) -> None:
    """Remove the session folder of each ended chat on this machine, its live processes ended first."""
    for run_id, why in sorted(ended.items()):
        root = settings.workspaces_dir / run_id
        if not (root / SESSION_MARKER).is_file():
            continue

        report.remove(f"session folder {root}", why, partial(_remove_folder, root))


def _remove_folder(root: Path) -> str | None:
    end_all(root)  # a live agent a crashed runner left
    return delete(root)


def _light(docker: DockerCli, report: Report) -> list[LightContainer] | None:
    try:
        docker.check()
        return docker.light_containers()
    except DockerError as exc:
        report.note(f"{SKIPPED} ({exc})")
        return None


def clean_light_containers(report: Report, docker: DockerCli, ended: dict[str, str]) -> None:
    """Remove each stopped shared light container, and the session folders of ended runs in the running ones."""
    found = _light(docker, report)
    for container in found or []:
        label = f"shared light container {container.name}"
        if container.state != "running":
            why = "no session uses it: it is stopped"
            report.remove(label, why, _call(partial(docker.remove_light, container.name)))
            continue
        try:
            folders = docker.sessions(container.name)
        except DockerError as exc:
            report.keep(label, f"its session folders cannot be listed ({exc})")
            continue
        for folder in folders:
            if folder in ended:
                what = f"session folder {folder} in {container.name}"
                report.remove(what, ended[folder], _call(partial(docker.end_session, container.name, folder)))
        report.keep(label, "it is running: its runner stops it once no session used it for `interactive.idle_stop`")


def reset_light_containers(report: Report, docker: DockerCli) -> None:
    """`fact reset`'s part: every shared light container and its volume."""
    for container in _light(docker, report) or []:
        why = "`uv run fact reset` removes every sandbox"
        report.remove(
            f"shared light container {container.name}", why, _call(partial(docker.remove_light, container.name))
        )
