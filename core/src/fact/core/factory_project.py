"""
The factory project: `factory`, a reserved project for the work the factory does for itself (`06-workflow-authoring.md`).

Its `.fact/` ships in the factory repository (`factory/.fact/`), so it changes only with the factory: the API
registers it at start, pointing at the checkout it runs from, and the worker loads it from its own pin, never from a
home clone. Its `project.yaml` has no runner pool a person edits: its runs use the factory setting
`factory.runner_pool`, which `as_factory` puts in its config.
"""

from pathlib import Path
from urllib.parse import urlparse

from fact.core.settings import REPO_ROOT, ProjectRef, Settings

FACTORY_PROJECT = "factory"  # reserved: `POST /api/v1/projects` refuses it
FACTORY_DIR = "factory"  # the factory project's home inside the factory repository: it holds `.fact/`


def factory_root(root: Path = REPO_ROOT) -> Path:
    """Return the factory project's folder (the one holding its `.fact/`) in the factory checkout at `root`."""
    return root / FACTORY_DIR


def is_factory(name: str) -> bool:
    return name == FACTORY_PROJECT


def factory_home(settings: Settings) -> str:
    """Return the factory repository as `owner/repo`, from `upgrade.repository` (its clone URL)."""
    path = urlparse(settings.upgrade.repository).path or settings.upgrade.repository
    path = path.split(":")[-1].strip("/").removesuffix(".git")  # an scp-like `git@github.com:owner/repo.git` too
    return "/".join(path.split("/")[-2:])


def factory_ref(settings: Settings, root: Path = REPO_ROOT) -> ProjectRef:
    """Return the factory project's registry entry: its home is the factory repository, its path the checkout's."""
    return ProjectRef(name=FACTORY_PROJECT, home=factory_home(settings), path=factory_root(root))
