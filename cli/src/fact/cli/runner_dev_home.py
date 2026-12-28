"""The runner home `fact runner join --dev` and `configure --dev` set: the checkout's of the `fact dev` running."""

from fact.cli.dev_lock import LOCK_NAME, DevLock
from fact.core.dev_home_files import DevHome
from fact.core.runner_home_files import HomeError
from fact.core.settings import REPO_ROOT, AppEnv, Settings


def dev_home(settings: Settings) -> DevHome:
    """Return the home of the `fact dev` running from this checkout; `HomeError` when none runs, or from another one."""
    if settings.env is not AppEnv.LOCAL:
        msg = f"FACT_ENV is {settings.env}: fact.local.yaml, which --dev writes, is read only when it is local"
        raise HomeError(msg)
    home = DevHome(settings)
    source = DevLock(settings.data_dir / LOCK_NAME).running_dev()
    if source is None:
        msg = "`fact dev` is not running, and --dev sets up its runner: start `uv run fact dev`, then run this again"
        raise HomeError(msg)
    if source.name and source.resolve() != REPO_ROOT.resolve():
        msg = f"`fact dev` runs from {source}: run this command there"
        raise HomeError(msg)
    return home
