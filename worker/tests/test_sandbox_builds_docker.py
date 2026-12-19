"""Sandbox images in a real Docker: one built on the stock image, and one lacking what fact needs refused."""

import shutil
import subprocess
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from docker_env import BASE_IMAGE, needs_docker
from fact.core.sandboxes import LABEL_PROJECT
from fact.worker import sandboxes
from fact.worker.sandbox_builds import build_sandboxes
from fact.worker.sandboxes import SandboxError, image_id

pytestmark = needs_docker

# a small stand-in for the stock image, with everything fact needs: the real one downloads the harnesses' CLIs
STOCK = f"""FROM {BASE_IMAGE}
RUN apk add --no-cache git git-lfs \\
    && adduser -D -u 1000 fact \\
    && mkdir /workspace && chown fact:fact /workspace \\
    && printf '#!/bin/sh\\n' > /usr/local/bin/claude && chmod +x /usr/local/bin/claude
LABEL fact-test-stock={{run}}
USER fact
"""
ON_STOCK = "ARG FACT_STOCK_IMAGE\nFROM ${FACT_STOCK_IMAGE}\nRUN touch /home/fact/added\n"


def _remove_images(label: str) -> None:
    listed = ["docker", "image", "ls", "--quiet", "--filter", f"label={label}"]
    found = subprocess.run(listed, capture_output=True, text=True, check=False).stdout.split()  # noqa: S603
    if found:
        subprocess.run(["docker", "image", "rm", "--force", *found], capture_output=True, check=False)  # noqa: S603, S607


@pytest.fixture
def project() -> Iterator[str]:
    name = f"needs-{uuid.uuid4().hex[:8]}"
    yield name
    if shutil.which("docker"):
        _remove_images(f"{LABEL_PROJECT}={name}")


@pytest.fixture
def stock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    folder = tmp_path / "stock é"
    folder.mkdir()
    run = uuid.uuid4().hex  # its own label: a fresh tag, and what is removed after it, never a real stock image
    (folder / "Dockerfile").write_text(STOCK.replace("{run}", run), encoding="utf-8")
    monkeypatch.setattr(sandboxes, "STOCK_FOLDER", folder)
    yield folder
    if shutil.which("docker"):
        _remove_images(f"fact-test-stock={run}")


def _checkout(root: Path, name: str, dockerfile: str) -> Path:
    folder = root / "home é" / ".fact" / "sandboxes" / name
    folder.mkdir(parents=True)
    (folder / "Dockerfile").write_text(dockerfile, encoding="utf-8")
    return root / "home é"


@pytest.mark.usefixtures("stock")
async def test_an_image_built_on_the_stock_image_builds_after_it_and_passes_the_check(
    tmp_path: Path, project: str
) -> None:
    checkout = _checkout(tmp_path, "box", ON_STOCK)

    tags = await build_sandboxes(project, checkout, {"box": frozenset({"claude"})})

    assert list(tags) == ["box"]
    assert await image_id(tags["box"], checkout) is not None


async def test_an_image_lacking_several_requirements_is_refused_naming_each_and_removed(
    tmp_path: Path, project: str
) -> None:
    checkout = _checkout(tmp_path, "bare", f"FROM {BASE_IMAGE}\nRUN mkdir /workspace\n")

    with pytest.raises(SandboxError) as refused:
        await build_sandboxes(project, checkout, {"bare": frozenset({"claude"})})

    message = str(refused.value)
    for missing in (
        "git;",
        "git-lfs",
        "the claude CLI",
        "the user fact (uid 1000)",
        "a /workspace",
        "FACT_STOCK_IMAGE",
    ):
        assert missing in message
    assert await image_id(sandboxes.sandbox_build(project, checkout, "bare").tag, checkout) is None
