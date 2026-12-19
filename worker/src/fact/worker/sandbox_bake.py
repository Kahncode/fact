"""
A project image built on the stock image in a GitHub runners job: one `docker buildx bake`, the stock image a target.

The job's buildx builder (`docker/setup-buildx-action`, a container of its own) cannot start `FROM` an image of the
VM's Docker, and the stock image is published nowhere (`docs/spec/sandboxes.md`, The stock image). The bake file holds
two targets: `stock`, the stock image from fact's folder, and `sandbox`, the project's, given `stock` as the named
context `fact-stock` and `FACT_STOCK_IMAGE=fact-stock`, so its `FROM ${FACT_STOCK_IMAGE}` starts from the target. Both
read and write GitHub's cache in their own scope, so the stock image's layers are those the job built just before.
"""

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from fact.core.sandbox_contract import STOCK_ARG
from fact.worker.sandboxes import SandboxBuild, run_build

STOCK_CONTEXT = "fact-stock"  # the named context, and the value of `FACT_STOCK_IMAGE`, the project image starts from
STOCK_TARGET = "stock"
SANDBOX_TARGET = "sandbox"


def bake_path(path: Path) -> str:
    """Return a build context's path as the bake file holds it: native, since buildx reads it on this machine."""
    return os.fspath(path.resolve())


def _target(build: SandboxBuild) -> dict[str, Any]:
    return {
        "context": bake_path(build.folder),
        "dockerfile": "Dockerfile",
        "tags": [build.tag],
        "labels": build.labels,
        "cache-from": [f"type=gha,scope={build.scope}"],
        "cache-to": [f"type=gha,mode=max,scope={build.scope}"],
    }


def bake_file(build: SandboxBuild, stock: SandboxBuild, *, no_cache: bool = False) -> dict[str, Any]:
    """Return the bake file that builds `build` on `stock`, `build` loaded into the VM's Docker."""
    sandbox = {
        **_target(build),
        "contexts": {STOCK_CONTEXT: f"target:{STOCK_TARGET}"},
        "args": {STOCK_ARG: STOCK_CONTEXT},
        "output": ["type=docker"],
        "no-cache": no_cache,
    }
    return {"target": {STOCK_TARGET: _target(stock), SANDBOX_TARGET: sandbox}}


async def bake(build: SandboxBuild, stock: SandboxBuild, *, no_cache: bool = False) -> None:
    """Build `build` on `stock` with `docker buildx bake`; raise `SandboxError` when it fails."""
    with tempfile.TemporaryDirectory(prefix="fact-bake-") as folder:
        path = Path(folder) / "docker-bake.json"
        path.write_text(json.dumps(bake_file(build, stock, no_cache=no_cache)), encoding="utf-8")
        await run_build(build, ["buildx", "bake", "--progress=plain", "--file", str(path), SANDBOX_TARGET])
