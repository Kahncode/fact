"""
Deploy a commit of `main` to Railway: what CI's `deploy` job runs on a version bump (`docs/deploy.md` §4).

    uv run --group deploy python scripts/railway_deploy.py <commit> [--confirm-destructive]

It applies `.railway/railway.py` with `FACT_DEPLOY_SHA=<commit>` (`scripts/railway_config.py`), so `api` and `sync`
build that commit, then waits until the API runs it (`GET /api/v1/version`), so the next deploy job (the same
concurrency group) starts from it. A commit older than the one the API runs is not deployed: two pushes whose CI ended
out of order never deploy the older one last. `--confirm-destructive` is passed when the push changed `.railway/`, a
change its PR's plan showed; otherwise a destructive plan fails the deploy. Needs `RAILWAY_TOKEN`, and `GITHUB_TOKEN`
and `GITHUB_REPOSITORY` to compare commits.
"""

import argparse
import json
import os
import sys
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import railway_config

WAIT_SECONDS = 20 * 60
POLL_SECONDS = 15


def compare(base: str, head: str) -> str:
    """Return GitHub's status of `head` against `base`: `ahead`, `behind`, `identical` or `diverged`."""
    url = f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/compare/{base}...{head}"
    request = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
        return json.load(response)["status"]


def should_deploy(commit: str, deployed: str | None, status: Callable[[str, str], str]) -> bool:
    """Return whether `commit` goes out: not when the API already runs it or a commit after it."""
    if deployed is None:
        return True  # the API says nothing usable: deploying is how it gets back
    return status(deployed, commit) in {"ahead", "diverged"}


def wait_for(commit: str, deployed: Callable[[], str | None], clock: Callable[[], float] = time.monotonic) -> bool:
    """Return True once the API runs `commit`, False after `WAIT_SECONDS`."""
    end = clock() + WAIT_SECONDS
    while clock() < end:
        if deployed() == commit:
            return True
        time.sleep(POLL_SECONDS)
    return False


def main(args: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1])
    parser.add_argument("commit")
    parser.add_argument("--confirm-destructive", action="store_true")
    options = parser.parse_args(args)
    commit = options.commit
    if not should_deploy(commit, railway_config.deployed_sha(), compare):
        print(f"railway_deploy: the API already runs {commit} or a later commit; nothing to deploy")
        return 0
    os.environ[railway_config.DEPLOY_SHA_VAR] = commit
    apply = ["apply", "--yes", *(["--confirm-destructive"] if options.confirm_destructive else [])]
    if code := railway_config.main(apply):
        return code
    if not wait_for(commit, railway_config.deployed_sha):
        print(f"railway_deploy: the API does not run {commit} after {WAIT_SECONDS // 60} min", file=sys.stderr)
        return 1
    print(f"railway_deploy: the API runs {commit}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
