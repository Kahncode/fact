"""
Choose the commit the `Deploy` workflow deploys when none is named: its `choose` job (`.github/workflows/deploy.yaml`).

    uv run --no-project python scripts/deploy_choice.py [--environment production] >> "$GITHUB_OUTPUT"

prints `sha=<commit>`, or `sha=` when there is nothing to deploy, and logs why on stderr and in the run's summary
(`GITHUB_STEP_SUMMARY`). The commit is the newest of `main`, after the one the API runs (any when it cannot say),
that is green by `railway_deploy.ci_green`, CI's own deploy's rule (`docs/spec/upgrades.md`, Deploys): a red or still
running CI, and a push of only docs (which has no CI run), are passed over; a red `test-windows` alone is not red. Its
`.railway/` need not be applied yet: its deploy applies it.

The hourly check chooses with the same `choose` and two rules of its own (`scripts/deploy_cron.py`).

It reads only GitHub's CI runs (`GITHUB_TOKEN` with `actions: read`, `GITHUB_REPOSITORY`) and the API's public
version, never a production secret, in a clone with `main`'s history. The deploy job checks again, once it holds the
concurrency group, that the commit is still ahead of the one the API runs (`manual_deploy.py --chosen`).
"""

import argparse
import os
import sys
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import railway_config
import railway_deploy
from deploy_repository import git

# How many of `main`'s newest commits are looked at, at most: each costs GitHub calls
MAX_COMMITS = 100

Runs = Callable[[str], list[list[dict]]]


def push_runs(commit: str) -> list[list[dict]]:
    """Return the jobs of each CI run of `commit`'s push to `main`."""
    path = f"actions/workflows/{railway_deploy.WORKFLOW}/runs?branch=main&event=push&head_sha={commit}"
    return [railway_deploy.run_jobs(run["id"]) for run in railway_deploy.github(path)["workflow_runs"]]


def candidates(history: list[str], deployed: str | None) -> list[str]:
    """Return `main`'s commits after `deployed`, newest first; its newest when the API cannot say what it runs."""
    if deployed in history:
        return history[: history.index(deployed)][:MAX_COMMITS]
    return history[:MAX_COMMITS]


def never(_commit: str) -> bool:
    return False


def choose(
    history: list[str],
    deployed: str | None,
    runs: Runs,
    log: Callable[[str], None],
    failed: Callable[[str], bool] = never,
) -> str | None:
    """
    Return the newest commit of `candidates` that is green, None when none is.

    A commit whose last deploy `failed` says failed is passed over: the hour's rule, never a person's.
    """
    for commit in candidates(history, deployed):
        if not any(railway_deploy.ci_green(jobs) for jobs in runs(commit)):
            log(f"passed over {commit}: its CI on main is not green, still runs or never ran")
        elif failed(commit):
            log(f"passed over {commit}: its last deploy failed; the hour does not try it again")
        else:
            return commit
    return None


def summary(line: str) -> None:
    """Say `line` in the log and in the run's summary."""
    print(f"deploy_choice: {line}", file=sys.stderr)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(path).open("a", encoding="utf-8") as file:
            file.write(f"{line}\n\n")


def main(args: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--environment", choices=railway_config.VERSION_URLS, default="production")
    options = parser.parse_args(args)
    history = git("rev-list", "--first-parent", "origin/main").split()
    deployed = railway_config.deployed_sha(railway_config.VERSION_URLS[options.environment])
    where = f"{options.environment} runs {deployed}" if deployed else "the API does not say what it runs"
    commit = choose(history, deployed, push_runs, lambda line: print(f"deploy_choice: {line}", file=sys.stderr))
    if commit is None:
        summary(f"Nothing to deploy: {where}, and no commit of main after it is green.")
    else:
        summary(f"Deploying `{commit}`, the newest green commit of main: {where}.")
    print(f"sha={commit or ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
