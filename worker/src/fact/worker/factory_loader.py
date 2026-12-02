"""
Load the factory project (`_factory`, `fact.core.factory_project`) from the factory checkout the worker runs from.

Never from a home clone: its `.fact/` is `factory/.fact/` in the worker's own pin, its home SHA the factory SHA and
its config version the git tree hash of `factory/.fact` at that SHA, so its build id is
`<factory SHA[:12]>+<that tree hash>` and a new version comes only with a new worker generation (the config rounds
skip it, `config_versions.py`). Its runner pool is the factory setting `factory.runner_pool`; one the settings do not
define is refused like any project's. With no workflow it loads, and is served by no Temporal worker.
"""

import re
from pathlib import Path

from fact.core.factory_project import FACTORY_DIR, FACTORY_PROJECT, factory_home, factory_root
from fact.core.project_config import FACT_DIR
from fact.core.settings import REPO_ROOT, Settings, get_settings
from fact.worker.git_push import run_git
from fact.worker.loader import ProjectWorkflows, WorkflowLoadError, load_checkout

FACTORY_FACT_DIR = f"{FACTORY_DIR}/{FACT_DIR}"
_SHA = re.compile(r"^[0-9a-f]{40}$")
_TREE = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")  # SHA-1, or SHA-256 in a repository using it


async def factory_config_version(factory: str, root: Path = REPO_ROOT) -> str:
    """Return the tree hash of `factory/.fact` at the factory SHA in the checkout at `root`."""
    if not _SHA.match(factory):
        msg = f"project {FACTORY_PROJECT}: the factory at {root} is not a git checkout, so {FACTORY_FACT_DIR} has no version"
        raise WorkflowLoadError(msg)
    code, lines = await run_git(["rev-parse", "--verify", f"{factory}:{FACTORY_FACT_DIR}"], root)
    tree = lines[0].strip() if code == 0 and lines else ""
    if not _TREE.match(tree):
        msg = f"project {FACTORY_PROJECT}: no {FACTORY_FACT_DIR}/ folder at {factory} in {root}"
        raise WorkflowLoadError(msg)
    return tree


async def load_factory_project(
    factory: str, settings: Settings | None = None, root: Path = REPO_ROOT, *, build_sandboxes: bool = True
) -> ProjectWorkflows:
    """
    Load the factory project from `factory/.fact/` of the factory checkout at `root`, at the factory SHA.

    Its sandbox images are built only when `build_sandboxes` (a runner), as for any project.
    """
    settings = settings or get_settings()
    try:
        tree = await factory_config_version(factory, root)
        return await load_checkout(
            FACTORY_PROJECT,
            factory_home(settings),
            factory_root(root),
            (factory, tree, factory),
            settings,
            build_sandboxes=build_sandboxes,
        )
    except WorkflowLoadError as exc:
        exc.home_sha = factory if _SHA.match(factory) else None
        raise
