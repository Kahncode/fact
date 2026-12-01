"""
The names and labels fact gives what it makes in Docker, shared by the worker (which makes them) and `fact cleanup`.

A sandbox image is tagged `fact-sandbox/<project>/<name>:<hash>`, the hash covering the sandbox folder's file paths and
contents, and labelled `fact.sandbox=true`. A run's container is `fact-run-<run_id>` and its volume `fact-ws-<run_id>`,
both labelled `fact.run=<run_id>`. Anything in Docker without these names or labels is not fact's.

fact ships one stock sandbox, `light` (`stock_sandboxes/light/` beside this module): the sandbox of every light
workspace (planning, onboarding), tagged `fact-sandbox/fact-stock/light:<hash>`. A runner's repository cache on a
`docker` pool is one volume per set of repositories, `fact-repos-<pool>-<hash>` labelled `fact.repos`, mounted at
`/repos` in each light container: a run sees no repository it may not read.
"""

import hashlib
from collections.abc import Iterable
from pathlib import Path

SANDBOXES_SUBDIR = Path(".fact") / "sandboxes"
IMAGE_PREFIX = "fact-sandbox/"
CONTAINER_PREFIX = "fact-run-"
VOLUME_PREFIX = "fact-ws-"
HASH_CHARS = 16
LABEL_SANDBOX = "fact.sandbox"  # `true` on every sandbox image fact builds
LABEL_PROJECT = "fact.project"
LABEL_NAME = "fact.sandbox.name"
LABEL_RUN = "fact.run"  # the run id, on the run's container and volume
LIGHT_SANDBOX = "light"  # fact's stock light image: every light workspace's sandbox on a `docker` pool
STOCK_PROJECT = "fact-stock"  # the project part of a stock sandbox's tag
STOCK_SANDBOXES = Path(__file__).parent / "stock_sandboxes"
REPOS_VOLUME_PREFIX = "fact-repos-"  # a `docker` pool's repository cache: `fact-repos-<pool>-<hash>`
LABEL_REPOS = "fact.repos"  # `true` on every repository cache volume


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


def image_tag(project: str, name: str, folder: Path) -> str:
    return f"{IMAGE_PREFIX}{project.lower()}/{name}:{folder_hash(folder)}"


def container_name(run_id: str) -> str:
    return f"{CONTAINER_PREFIX}{run_id}"


def volume_name(run_id: str) -> str:
    return f"{VOLUME_PREFIX}{run_id}"


def stock_tag(name: str = LIGHT_SANDBOX) -> str:
    """Return the tag of fact's stock sandbox `name`, from its folder's contents."""
    return image_tag(STOCK_PROJECT, name, STOCK_SANDBOXES / name)


def repos_volume(pool: str, full_names: Iterable[str]) -> str:
    """Return the repository cache volume of `pool` for exactly these repositories (case-insensitive)."""
    names = ",".join(sorted({name.lower() for name in full_names}))
    return f"{REPOS_VOLUME_PREFIX}{pool}-{hashlib.sha256(names.encode()).hexdigest()[:HASH_CHARS]}"
