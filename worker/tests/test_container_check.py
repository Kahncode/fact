"""The test container that tells whether this machine's Docker starts one, and the image builds it guards."""

from pathlib import Path

import pytest
from fact.core.refusals import RefusalClass
from fact.worker import sandbox_builds, sandboxes, version_checks
from fact.worker.container_check import ContainersFailError, check_containers
from fact.worker.load_errors import DOCKER, WorkflowLoadError
from fact.worker.sandboxes import SandboxBuild, SandboxError

HUNG = (-1, [])
DAEMON_500 = "ERROR: request returned 500 Internal Server Error for API route and version http://docker/_ping"
IMAGES = (0, ["c0ffee", "decaf"])
GONE = (125, ["docker: Error response from daemon: No such image: c0ffee:latest", "Run 'docker run --help'"])


@pytest.mark.parametrize(
    ("answers", "fails"),
    [
        ({"image": IMAGES, "rm": (1, ["No such container"]), "run": (0, [])}, None),
        ({"image": IMAGES, "rm": (0, []), "run": (127, ["exec: /bin/sh: not found"])}, None),  # it got to start it
        ({"image": (0, [])}, None),  # no image of fact's yet: nothing to start
        ({"image": IMAGES, "rm": (0, []), "run c0ffee": GONE, "run decaf": (0, [])}, None),  # removed since the list
        ({"image": IMAGES, "rm": (0, []), "run": GONE}, None),  # all of them removed: nothing to start
        ({"image": IMAGES, "rm": (0, []), "run c0ffee": GONE, "run decaf": (125, ["no space left"])}, "no space left"),
        ({"image": IMAGES, "rm": (0, []), "run": HUNG}, "no answer"),
        ({"image": IMAGES, "rm": (0, []), "run": (125, ["no space left on device"])}, "no space left"),
        ({"image": IMAGES, "rm": HUNG}, "no answer"),
        ({"image": (1, [DAEMON_500])}, "500 Internal Server Error"),
    ],
)
async def test_docker_works_when_a_container_starts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, answers: dict[str, tuple[int, list[str]]], fails: str | None
) -> None:
    async def docker(args: list[str], _cwd: Path, _timeout: float) -> tuple[int, list[str]]:
        image = next((image for image in IMAGES[1] if image in args), "")
        return answers.get(f"{args[0]} {image}") or answers[args[0]]

    monkeypatch.setattr(sandboxes, "docker", docker)

    if fails is None:
        await check_containers(tmp_path, "watch")
        return
    with pytest.raises(ContainersFailError, match=fails):
        await check_containers(tmp_path, "watch")


@pytest.mark.parametrize(
    ("cause", "starts", "refusal"),
    [
        ('ERROR: failed to solve: process "/bin/sh -c false" exited 1', [True, True], RefusalClass.PROJECT),
        (DAEMON_500, [True, True], RefusalClass.MACHINE),  # Docker works again by the time it is tried
        ("no output", [True, False], RefusalClass.MACHINE),  # it broke during the build
        ("never built", [False], RefusalClass.MACHINE),
    ],
)
async def test_a_build_that_fails_for_docker_is_the_machine_s_problem_and_tried_again(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, cause: str, starts: list[bool], refusal: RefusalClass
) -> None:
    left = list(starts)

    async def check(_cwd: Path, _caller: str) -> None:
        if not left.pop(0):
            msg = "Docker cannot start containers"
            raise ContainersFailError(msg)

    async def answers(*_args: object) -> None:
        return None

    async def build(build: SandboxBuild, *_args: object) -> None:
        msg = f"sandbox failed to build (exit 1): {cause}"
        raise SandboxError(msg, build.name)

    monkeypatch.setattr(sandbox_builds, "check_docker", answers)
    monkeypatch.setattr(sandbox_builds, "image_id", answers)  # no image yet
    monkeypatch.setattr(sandbox_builds, "check_containers", check)
    monkeypatch.setattr(sandbox_builds, "build_image", build)

    with pytest.raises(WorkflowLoadError) as failed:
        await version_checks.sandbox_images("acme", tmp_path, {"stock": ()})

    assert failed.value.refusal_class == refusal
    assert (failed.value.cause == DOCKER) is (refusal == RefusalClass.MACHINE)
