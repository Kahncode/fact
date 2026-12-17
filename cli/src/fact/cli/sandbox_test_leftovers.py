"""
`fact cleanup`'s part for what an interrupted run of fact's own Docker tests left: containers, volumes and images.

Their image is `fact-test/...` (`worker/tests/docker_runner_fixtures.py`), which no factory run uses, so their run ids,
which the database does not know, are never mistaken for a real run's. One younger than `GRACE` stays: its tests may
still run.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from fact.cli.removal import Report
from fact.cli.sandbox_docker import DockerCli, DockerError
from fact.core.sandboxes import TEST_IMAGE_PREFIX

GRACE = timedelta(hours=1)
WHY = "left by an interrupted test run"


def interrupted_runs(docker: DockerCli, now: datetime | None = None) -> dict[str, str]:
    """Return each run id an interrupted test left a container of, and why it goes; none without Docker."""
    cutoff = (now or datetime.now(UTC)) - GRACE
    try:
        docker.check()
        created = docker.created_containers(TEST_IMAGE_PREFIX)
    except DockerError:
        return {}  # the sandbox cleanup says so
    return {container.run_id: WHY for container, at in created if container.run_id is not None and at < cutoff}


def clean_test_images(report: Report, docker: DockerCli, now: datetime | None = None) -> None:
    """Remove the test images no container uses, once the containers of `interrupted_runs` are gone."""
    cutoff = (now or datetime.now(UTC)) - GRACE
    try:
        docker.check()
        used = {
            container.image for container in docker.containers() if f"container {container.name}" not in report.removed
        }
        images = docker.created_images(TEST_IMAGE_PREFIX)
    except DockerError:
        return
    for ref, at in images:
        if at < cutoff and ref not in used:
            report.remove(f"test image {ref}", WHY, _removal(docker, ref))


def _removal(docker: DockerCli, ref: str) -> Callable[[], str | None]:
    def run() -> str | None:
        try:
            docker.remove_image(ref)
        except DockerError as exc:
            return str(exc)
        return None

    return run
