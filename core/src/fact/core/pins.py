"""
The pinned checkouts on disk under `pinned_dir`: `factory/<sha>`, `projects/<project>/<sha>` and the `current` file.

`fact use` writes the factory pins and `current`; a worker clones the project pins it loads. A folder that is not
named by a full SHA (a `.trash-<sha>` left by `fact cleanup`, a clone in progress) is not a pin.
"""

import re
from dataclasses import dataclass
from pathlib import Path

CURRENT_FILE = "current"
FACTORY_SUBDIR = "factory"
PROJECTS_SUBDIR = "projects"
TRASH_PREFIX = ".trash-"  # a checkout being deleted is renamed `.trash-<name>` first, so it is never taken for a pin
SHA = re.compile(r"^[0-9a-f]{40}$")


@dataclass(frozen=True)
class Pin:
    sha: str
    project: str | None = None  # None: a factory pin

    @property
    def label(self) -> str:
        if self.project is None:
            return f"pinned/{FACTORY_SUBDIR}/{self.sha}"
        return f"pinned/{PROJECTS_SUBDIR}/{self.project}/{self.sha}"


def current_sha(pinned_dir: Path) -> str | None:
    """Return the SHA `pinned/current` names, None when nothing (or nothing valid) is pinned."""
    file = pinned_dir / CURRENT_FILE
    try:
        sha = file.read_text(encoding="utf-8").strip() if file.is_file() else ""
    except OSError:
        return None
    return sha if SHA.match(sha) else None


def _shas(folder: Path) -> list[str]:
    if not folder.is_dir():
        return []
    return sorted(p.name for p in folder.iterdir() if p.is_dir() and SHA.match(p.name))


def on_disk(pinned_dir: Path) -> list[Pin]:
    """Every factory pin, then every project pin, in name order."""
    pins = [Pin(sha) for sha in _shas(pinned_dir / FACTORY_SUBDIR)]
    projects = pinned_dir / PROJECTS_SUBDIR
    if projects.is_dir():
        for project in sorted(p for p in projects.iterdir() if p.is_dir()):
            pins += [Pin(sha, project.name) for sha in _shas(project)]
    return pins
