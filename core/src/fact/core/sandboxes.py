"""
The names and labels fact gives what it makes in Docker, shared by the worker (which makes them) and `fact.cli.ops cleanup`.

A sandbox image is tagged `fact-sandbox/<project>/<name>:<hash>`, the hash covering the sandbox folder's file paths and
contents, and labelled `fact.sandbox=true`. A run's container is `fact-run-<run_id>` and its volume `fact-ws-<run_id>`,
both labelled `fact.run=<run_id>`. Anything in Docker without these names or labels is not fact's.
"""

import hashlib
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
