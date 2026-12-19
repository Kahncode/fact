"""
The factory versions `fact runner` and `fact control` run: a pin per version, without its UI.

A version is checked out as `fact use` does (`pinned_dir/factory/<sha>`, a detached worktree, `.env` copied, `uv sync
--locked`), but neither its LFS files nor its UI are built: a worker needs neither. A later `fact use` of the same SHA
keeps the checkout and adds them. The versions are fetched from this checkout's `origin` when it is a git checkout
(a runner's clone of fact); where there is none (the control worker's image, whose disk starts empty) from a clone of
`upgrade.repository` under `<data_dir>/repos/factory`, made at first use. A drained version's checkout is removed by
the supervisor's cleanup (`fact.cli.leftovers`).
"""

import os
from pathlib import Path

from fact.cli.use import (
    _checkout,
    _run,
    copy_secrets,
    factory_checkout,
    latest,
    sync_argv,
    venv_python,
)
from fact.core.settings import REPO_ROOT, Settings

FACTORY_CLONE = Path("repos") / "factory"


def factory_repo(settings: Settings, repo: Path = REPO_ROOT) -> Path:
    """Return the git repository versions are fetched into: `repo` when it is a checkout, else a clone made once."""
    if (repo / ".git").exists():
        return repo
    clone = settings.data_dir / FACTORY_CLONE
    if not (clone / ".git").exists():
        clone.parent.mkdir(parents=True, exist_ok=True)
        _run(["git", "clone", "--no-checkout", settings.upgrade.repository, str(clone)], clone.parent)
    return clone


def prepare_version(settings: Settings, sha: str, uv: str, repo: Path) -> Path:
    """Fetch `repo`, check commit `sha` (whole, or the 12 characters of a build id) out and sync it; return it."""
    full = latest(sha, repo)
    checkout = factory_checkout(settings, full)
    if venv_python(checkout).exists() and (checkout / "pyproject.toml").is_file():
        os.utime(checkout)  # in use again: a cleanup now keeps it until a generation names it (`fact.cli.leftovers`)
        return checkout  # prepared before: a restart, a rollback, or a version both a generation and `fact use` pinned
    _checkout(repo, checkout, full)
    copy_secrets(repo, checkout)
    _run(sync_argv(uv), checkout)
    os.utime(checkout)
    return checkout
