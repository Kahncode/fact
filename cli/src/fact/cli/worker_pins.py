"""
The factory versions `fact runner` runs from a checkout of fact: a pin per version, without its UI.

A version is checked out as `fact use` does (`pinned_dir/factory/<sha>`, a detached worktree, `.env` and `fact.local.yaml` copied, `uv sync
--locked`), but neither its LFS files nor its UI are built: a worker needs neither. A later `fact use` of the same SHA
keeps the checkout and adds them. The versions are fetched from this checkout's `origin`. A drained version's
checkout is removed by the supervisor's cleanup (`fact.cli.leftovers`).
"""

import os
from pathlib import Path

from fact.cli.use import (
    _checkout,
    _run,
    factory_checkout,
    latest,
    sync_argv,
    venv_python,
)
from fact.core.dev_home_files import copy_secrets
from fact.core.settings import Settings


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
