"""Real-Docker tests skip when Docker (running Linux containers) is not there; CI on Linux always runs them."""

import shutil
import subprocess

import pytest

# pinned by digest so every run builds from the same base; `apk add` still needs the Alpine mirrors
BASE_IMAGE = "alpine:3.24.4@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf"


def _linux_docker() -> bool:
    if shutil.which("docker") is None:
        return False
    info = subprocess.run(
        ["docker", "info", "--format", "{{.OSType}}"],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    return info.returncode == 0 and info.stdout.strip() == "linux"


needs_docker = pytest.mark.skipif(not _linux_docker(), reason="needs Docker running Linux containers")
