"""
Load fact's built-in workflows (`builtin/.fact/`, `fact.core.builtin_workflows`) at the factory SHA the worker runs.

Never from a home clone: from the worker's own checkout, or, for an installed runner, from that commit fetched into
the bases store, as the factory project is (`factory_loader.shipped_folder`). They are imported once per process
(`load_builtin`, under the name `_builtin`) and served for each project a runner serves whose `project.yaml` reads
(`for_project`): a version of that project with `built_in` set, polled on `builtin-<project>` in the project's
namespace, on its pool. Its home SHA is the factory SHA and its config version the tree hash of `builtin/.fact`, so its
build id is `<factory SHA[:12]>+<that tree hash>`, the same for every project, and it changes only with fact's version.
"""

from dataclasses import replace
from pathlib import Path

from fact.core.builtin_workflows import BUILTIN_DIR
from fact.core.pools import RunnerPoolSettings
from fact.core.settings import REPO_ROOT, Settings, get_settings
from fact.worker.factory_loader import shipped_folder, stock_image
from fact.worker.loader import ProjectWorkflows, WorkflowLoadError, load_checkout

BUILTIN_NAME = "_builtin"  # what their modules are imported under: no project's, a system name (`_`)


async def load_builtin(
    factory: str, settings: Settings | None = None, root: Path = REPO_ROOT, *, build_sandboxes: bool = True
) -> ProjectWorkflows:
    """
    Load the built-in workflows from `builtin/.fact/` at the factory SHA: of the checkout at `root`, else fetched.

    A runner (`build_sandboxes`) builds fact's stock image for them, as their light workspaces take it.
    """
    settings = settings or get_settings()
    folder, tree = await shipped_folder(factory, BUILTIN_DIR, settings, root, BUILTIN_NAME)
    try:
        loaded = await load_checkout(
            BUILTIN_NAME, "", folder, (factory, tree, factory), settings, build_sandboxes=False, builtin=True
        )
    except WorkflowLoadError as exc:
        exc.home_sha = factory
        raise
    return await stock_image(loaded) if build_sandboxes else loaded


def for_project(
    builtin: ProjectWorkflows, project: str, home: str, pool: RunnerPoolSettings, settings: Settings
) -> ProjectWorkflows:
    """Return the built-in workflows as served for `project` (home `home`) on its pool `pool` (keyed), as `settings` run it."""
    return replace(builtin, project=project, home=home, pool=pool, run=settings.runner.entry(pool.name))
