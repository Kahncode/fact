"""
Check what the hourly `Deploy` checks and a run by hand does not: `scripts/deploy_choice.py --scheduled`.

The `Deploy` workflow (`.github/workflows/deploy.yaml`) runs every hour on `schedule` (`docs/spec/upgrades.md`, Deploys):

- `busy`: a job of the deploys' concurrency group, `railway-<environment>`, running or waiting: CI's `deploy` or
  `railway-apply`, or another `Deploy`'s `deploy <sha>`. GitHub keeps one waiting job per group and cancels the one
  before when another queues, so the hour's deploy queueing behind them could cancel a `.railway/` apply or a version
  bump's deploy. It does nothing instead, and the next hour looks again.
- `last_failed`: whether a commit's last deploy failed, by CI's `deploy` job in the commit's own push run or a
  `Deploy`'s `deploy <sha>` job naming it, whichever ended last. The hour never tries such a commit again: one that
  cannot start would disturb the factory every hour. A newer commit, or a person, does. A skipped or canceled job
  deployed nothing and does not count.

It reads only GitHub's runs (`GITHUB_TOKEN` with `actions: read`, `GITHUB_REPOSITORY`).
"""

import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import railway_deploy
from railway_deploy import git

DEPLOY_WORKFLOW = "deploy.yaml"
# The `Deploy` workflow's job is named after the commit it deploys (a person may name it by a short SHA)
DEPLOY_PREFIX = "deploy "
# CI's jobs in the group; `deploy` is also the name `railway_deploy.DEPLOY_JOB` gives the version bump's
CI_GROUP_JOBS = {railway_deploy.DEPLOY_JOB, "railway-apply"}
# How many of each workflow's newest runs on `main` are looked at for a job of the group: CI runs within 10 minutes
RECENT_RUNS = 30
# How many `Deploy` runs are looked at for the deploys of the commits the hour may choose, at most
DEPLOY_RUNS = 100
SHORT_SHA = 7
FAILED = {"failure", "timed_out"}
ENDED = FAILED | {"success"}

Jobs = Callable[[int], list[dict]]


def in_group(job: dict) -> bool:
    return job["name"] in CI_GROUP_JOBS or job["name"].startswith(DEPLOY_PREFIX)


def busy(runs: list[dict], jobs: Jobs, own_run: int | None) -> list[str]:
    """Return the jobs of the group that `runs` (CI's and `Deploy`'s) have running or waiting, but `own_run`'s."""
    found = []
    for run in runs:
        if run["status"] == "completed" or run["id"] == own_run:
            continue
        found += [job["name"] for job in jobs(run["id"]) if in_group(job) and job["status"] != "completed"]
    return found


def open_group_jobs(own_run: int | None) -> list[str]:
    """Return the jobs of the group running or waiting now, among CI's and `Deploy`'s newest runs on `main`."""
    runs = []
    for workflow in (railway_deploy.WORKFLOW, DEPLOY_WORKFLOW):
        path = f"actions/workflows/{workflow}/runs?branch=main&per_page={RECENT_RUNS}"
        runs += railway_deploy.github(path)["workflow_runs"]
    return busy(runs, railway_deploy.run_jobs, own_run)


def names(job: dict, commit: str) -> bool:
    """Return whether `job`, a `Deploy`'s `deploy <sha>`, deployed `commit`."""
    sha = job["name"].removeprefix(DEPLOY_PREFIX).strip().lower()
    return len(sha) >= SHORT_SHA and commit.startswith(sha)


def last_failed(commit: str, ci_jobs: list[dict], deploy_jobs: list[dict]) -> bool:
    """
    Return whether the last deploy of `commit` failed.

    `ci_jobs` are the jobs of CI's push runs of `commit`, `deploy_jobs` the `deploy <sha>` jobs of `Deploy`'s runs.
    """
    attempts = [job for job in ci_jobs if job["name"] == railway_deploy.DEPLOY_JOB]
    attempts += [job for job in deploy_jobs if job["name"].startswith(DEPLOY_PREFIX) and names(job, commit)]
    ended = [job for job in attempts if job["conclusion"] in ENDED]
    return bool(ended) and max(ended, key=lambda job: job["completed_at"])["conclusion"] in FAILED


def since(commit: str) -> str:
    """Return when `commit` was committed, in UTC as GitHub's `created` filter takes it: no deploy of it is older."""
    stamp = datetime.fromtimestamp(int(git("log", "-1", "--format=%ct", commit)), UTC)
    return stamp.strftime("%Y-%m-%dT%H:%M:%SZ")


def deploy_jobs(oldest: str) -> list[dict]:
    """Return the `deploy <sha>` jobs of `Deploy`'s ended runs on `main` since `oldest`, a commit, was made."""
    path = (
        f"actions/workflows/{DEPLOY_WORKFLOW}/runs?branch=main&status=completed"
        f"&per_page={DEPLOY_RUNS}&created=%3E%3D{since(oldest)}"
    )
    runs = railway_deploy.github(path)["workflow_runs"]
    return [job for run in runs for job in railway_deploy.run_jobs(run["id"]) if job["name"].startswith(DEPLOY_PREFIX)]
