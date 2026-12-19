"""
The names and labels fact gives what it makes in Docker, shared by the worker (which makes them) and `fact cleanup`.

A sandbox image is tagged `fact-sandbox/<project>/<name>:<hash>`, the hash covering the sandbox folder's file paths and
contents, and labeled `fact.sandbox=true`. A run's container is `fact-run-<run_id>` and its volume `fact-ws-<run_id>`,
both labeled `fact.run=<run_id>`. Anything in Docker without these names or labels is not fact's.

fact ships one image, the stock image (`stock_sandbox/` beside this module), tagged `fact-sandbox/fact-stock/stock:<hash>`:
the sandbox of every light workspace (planning, onboarding, AI edit) and of every workflow whose project names none
(`chosen_sandbox`), named `stock` in a version's images. A project's own image builds on it when its Dockerfile
declares `ARG FACT_STOCK_IMAGE` (`builds_on_stock`): the runner passes the stock image's tag there, and that image's tag
also covers the stock folder's hash, so it is built again when the stock image's files change. A runner's repository cache on a
`docker` pool is one volume per set of repositories, `fact-repos-<project>.<pool>-<hash>` labeled `fact.repos`, mounted at
`/repos` in each light container: a run sees no repository it may not read. `fact-harness` at a factory SHA is
installed once per runner in a volume of its own, `fact-tools-harness-<sha>` labeled `fact.tools=harness`, mounted
read-only in every run's container (`fact.worker.runners.sandbox_harness`), and the pinned betterleaks once per version
and platform in `fact-tools-betterleaks-<version>-<platform>` labeled `fact.tools=betterleaks`
(`fact.worker.runners.sandbox_tools`).
A pool's shared light container, where its chats run (`fact-light-...`, labeled `fact.light`), is named in
`fact.core.light_sandbox`.
"""

import hashlib
import re
from collections.abc import Iterable
from pathlib import Path

from fact.core.pools import pool_slug

SANDBOXES_SUBDIR = Path(".fact") / "sandboxes"
IMAGE_PREFIX = "fact-sandbox/"
TEST_IMAGE_PREFIX = "fact-test/"  # the images fact's own Docker tests build: never a factory run's
CONTAINER_PREFIX = "fact-run-"
VOLUME_PREFIX = "fact-ws-"
HASH_CHARS = 16
LABEL_SANDBOX = "fact.sandbox"  # `true` on every sandbox image fact builds
LABEL_PROJECT = "fact.project"
LABEL_NAME = "fact.sandbox.name"
LABEL_RUN = "fact.run"  # the run id, on the run's container and volume
STOCK_SANDBOX = "stock"  # fact's stock image, by its name in a version's images
STOCK_PROJECT = "fact-stock"  # the project part of the stock image's tag
STOCK_FOLDER = Path(__file__).parent / "stock_sandbox"  # its build context
STOCK_ARG = "FACT_STOCK_IMAGE"  # the build argument a project's image takes the stock image's tag from
_STOCK_ARG = re.compile(rf"^\s*ARG\s+{STOCK_ARG}\b", re.IGNORECASE | re.MULTILINE)
REPOS_VOLUME_PREFIX = "fact-repos-"  # a `docker` pool's repository cache: `fact-repos-<project>.<pool>-<hash>`
LABEL_REPOS = "fact.repos"  # `true` on every repository cache volume
TOOLS_VOLUME_PREFIX = "fact-tools-"  # every tools volume: `fact-tools-<tool>-...`
HARNESS_VOLUME_PREFIX = "fact-tools-harness-"  # `fact-harness` installed at a factory SHA: `fact-tools-harness-<sha>`
BETTERLEAKS_VOLUME_PREFIX = "fact-tools-betterleaks-"  # `fact-tools-betterleaks-<version>-<platform>`
LABEL_TOOLS = "fact.tools"  # the tool a tools volume holds: `betterleaks`, `harness`


def folder_hash(folder: Path) -> str:
    """Hash every file's path (relative, `/`-separated) and contents, in path order."""
    digest = hashlib.sha256()
    files = sorted((p.relative_to(folder).as_posix(), p) for p in folder.rglob("*") if p.is_file())
    for rel, path in files:
        data = path.read_bytes()
        for part in (rel.encode(), str(len(data)).encode(), data):
            digest.update(part)
            digest.update(b"\0")
    return digest.hexdigest()[:HASH_CHARS]


def builds_on_stock(folder: Path) -> bool:
    """Whether the sandbox folder's `Dockerfile` declares `ARG FACT_STOCK_IMAGE`: it is then built on the stock image."""
    dockerfile = folder / "Dockerfile"
    return (
        dockerfile.is_file() and _STOCK_ARG.search(dockerfile.read_text(encoding="utf-8", errors="replace")) is not None
    )


def image_tag(project: str, name: str, folder: Path, stock: Path = STOCK_FOLDER) -> str:
    """
    Return the tag of sandbox `name`'s image, built from `folder`.

    Its hash covers the folder and, for an image built on the stock image (`builds_on_stock`), the stock folder `stock`
    too, so a change to either gives it a new tag; an image that starts from another keeps its tag.
    """
    digest = folder_hash(folder)
    if builds_on_stock(folder):
        digest = hashlib.sha256(f"{digest}\0{folder_hash(stock)}".encode()).hexdigest()[:HASH_CHARS]
    return f"{IMAGE_PREFIX}{project.lower()}/{name}:{digest}"


def stock_tag(stock: Path = STOCK_FOLDER) -> str:
    """Return the tag of fact's stock image, built from the folder `stock` (this fact's own by default)."""
    return image_tag(STOCK_PROJECT, STOCK_SANDBOX, stock)


def chosen_sandbox(named: str | None, default_sandbox: str | None, *, light: bool = False) -> str:
    """
    Return the sandbox a workflow runs in: the one it names, else the stock image (`stock`).

    A workflow naming none runs in the project's `default_sandbox` when it has one, a light workspace in the stock
    image whatever the default.
    """
    if named is not None:
        return named
    if light:
        return STOCK_SANDBOX
    return default_sandbox or STOCK_SANDBOX


def container_name(run_id: str) -> str:
    return f"{CONTAINER_PREFIX}{run_id}"


def volume_name(run_id: str) -> str:
    return f"{VOLUME_PREFIX}{run_id}"


def harness_volume(sha: str) -> str:
    """Name the volume holding `fact-harness` installed at factory SHA `sha`."""
    return f"{HARNESS_VOLUME_PREFIX}{sha}"


def repos_volume(pool: str, full_names: Iterable[str]) -> str:
    """Return the repository cache volume of `pool` (its key) for exactly these repositories (case-insensitive)."""
    names = ",".join(sorted({name.lower() for name in full_names}))
    return f"{REPOS_VOLUME_PREFIX}{pool_slug(pool)}-{hashlib.sha256(names.encode()).hexdigest()[:HASH_CHARS]}"
