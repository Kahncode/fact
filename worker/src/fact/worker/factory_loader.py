"""
Load the factory project (`_factory`, `fact.core.factory_project`) at the factory SHA the worker runs.

Never from a home clone: its `.fact/` is `factory/.fact/` in the worker's own pin, or, for an installed runner, which
has no checkout of fact, of that commit fetched into the bases store as `extends: stock` is
(`fact.worker.base_store`). Its home SHA is the factory SHA and
its config version the git tree hash of `factory/.fact` at that SHA, so its build id is
`<factory SHA[:12]>+<that tree hash>` and a new version comes only with a new worker generation (the config rounds
skip it, `config_versions.py`). Its runner pools are the factory's own (`pools`, `factory.runner_pool` names the one it
runs on). With no workflow it loads, and is served by no Temporal worker. A runner serves it on every pool it serves
(AI edit runs on its subject's), so it also builds fact's stock light image, for a `docker` pool among them.
"""

import re
from dataclasses import replace
from pathlib import Path

from fact.core.factory_project import FACTORY_DIR, FACTORY_PROJECT, factory_home, factory_root
from fact.core.logging import get_logger
from fact.core.project_config import FACT_DIR
from fact.core.sandboxes import STOCK_SANDBOX
from fact.core.settings import REPO_ROOT, Settings, get_settings
from fact.worker.base_store import BASES_SUBDIR, extracted, factory_repo, git, has_commit
from fact.worker.host_git import run_git
from fact.worker.loader import ProjectWorkflows, WorkflowLoadError, load_checkout
from fact.worker.version_checks import sandbox_images

log = get_logger(__name__)

FACTORY_FACT_DIR = f"{FACTORY_DIR}/{FACT_DIR}"
_SHA = re.compile(r"^[0-9a-f]{40}$")
_TREE = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")  # SHA-1, or SHA-256 in a repository using it


async def factory_config_version(factory: str, root: Path = REPO_ROOT) -> str:
    """Return the tree hash of `factory/.fact` at the factory SHA in the repository at `root`."""
    if not _SHA.match(factory):
        msg = f"project {FACTORY_PROJECT}: the factory at {root} is not a git checkout, so {FACTORY_FACT_DIR} has no version"
        raise WorkflowLoadError(msg)
    code, lines = await run_git(["rev-parse", "--verify", f"{factory}:{FACTORY_FACT_DIR}"], root)
    tree = lines[0].strip() if code == 0 and lines else ""
    if not _TREE.match(tree):
        msg = f"project {FACTORY_PROJECT}: no {FACTORY_FACT_DIR}/ folder at {factory} in {root}"
        raise WorkflowLoadError(msg)
    return tree


async def _factory_folder(factory: str, settings: Settings, root: Path) -> tuple[Path, str]:
    """Return the folder holding the factory project's `.fact/`, and its config version: `root`'s, else fetched."""
    folder = factory_root(root)
    if not _SHA.match(factory) or ((folder / FACT_DIR).is_dir() and await has_commit(root, factory)):
        return folder, await factory_config_version(factory, root)
    store = settings.data_dir / BASES_SUBDIR
    repo = await factory_repo(store, root, settings.upgrade.repository, factory)
    version = await factory_config_version(factory, repo)
    tree = await git(["rev-parse", "--verify", f"{factory}:{FACTORY_DIR}"], repo)
    return await extracted(store, repo, tree.strip()), version


async def load_factory_project(
    factory: str, settings: Settings | None = None, root: Path = REPO_ROOT, *, build_sandboxes: bool = True
) -> ProjectWorkflows:
    """
    Load the factory project from `factory/.fact/` at the factory SHA: of the checkout at `root`, else fetched.

    Its sandbox images are built only when `build_sandboxes` (a runner), as for any project.
    """
    settings = settings or get_settings()
    try:
        folder, tree = await _factory_folder(factory, settings, root)
        loaded = await load_checkout(
            FACTORY_PROJECT,
            factory_home(settings),
            folder,
            (factory, tree, factory),
            settings,
            build_sandboxes=build_sandboxes,
        )
    except WorkflowLoadError as exc:
        exc.home_sha = factory if _SHA.match(factory) else None
        raise
    if build_sandboxes and loaded.workflows:
        return await _stock_image(loaded)
    return loaded


async def _stock_image(loaded: ProjectWorkflows) -> ProjectWorkflows:
    """
    Add fact's stock image to a runner's factory version when a `docker` pool may run it (AI edit's subjects).

    The factory serves every pool (`version_workers.py`), and its workflows' light workspaces take the stock image, so
    a runner builds it even when the factory's own pool is not `docker`. Without Docker it is left out, logged: an
    edit on that runner's `docker` pool then fails at its workspace, and nothing else does.
    """
    if STOCK_SANDBOX in loaded.sandbox_images:
        return loaded
    try:
        images = await sandbox_images(FACTORY_PROJECT, loaded.checkout, {STOCK_SANDBOX: frozenset()})
    except WorkflowLoadError as exc:
        log.warning("factory_stock_image_missing", error=str(exc))
        return loaded
    return replace(loaded, sandbox_images={**loaded.sandbox_images, **images})
