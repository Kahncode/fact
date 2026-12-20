"""
Choose the commit the `Deploy` workflow deploys when none is named: its `choose` job (`.github/workflows/deploy.yaml`).

    uv run --no-project python scripts/deploy_choice.py [--environment production] [--scheduled] >> "$GITHUB_OUTPUT"

prints `sha=<commit>`, or `sha=` when there is nothing to deploy, and logs why on stderr and in the run's summary
(`GITHUB_STEP_SUMMARY`). The commit is the newest of `main`, after the one the API runs (any when it cannot say),
that is green and whose `.railway/` is applied (`docs/spec/upgrades.md`, Deploys):

- green by `railway_deploy.ci_green`, CI's own deploy's rule: a red or still running CI, and a push of only docs
  (which has no CI run), are passed over; a red `test-windows` alone is not red;
- the newest `.railway/` change at or before it has a successful `railway-apply` or `deploy` job in its own CI run,
  or a later version bump's `deploy` succeeded (it applies its whole `.railway/`, that change included). Otherwise
  the code may need configuration Railway does not have yet, so that commit and every one after it until the next
  applied change are passed over.

`--scheduled` is the hourly run's (`scripts/deploy_schedule.py`): it chooses nothing while a job of the deploys'
concurrency group runs or waits, and passes over a commit whose last deploy failed. A run by hand does neither.

It reads only GitHub's CI and `Deploy` runs (`GITHUB_TOKEN` with `actions: read`, `GITHUB_REPOSITORY`) and the API's public
version, never a production secret, in a clone with `main`'s history. The deploy job checks again, once it holds the
concurrency group, that the commit is still ahead of the one the API runs (`manual_deploy.py --chosen`).
"""

import argparse
import os
import sys
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import deploy_changes
import deploy_schedule
import railway_config
import railway_deploy
from railway_deploy import git

# How many of `main`'s newest commits are looked at, at most: each costs GitHub calls
MAX_COMMITS = 100
APPLYING_JOBS = {"railway-apply", railway_deploy.DEPLOY_JOB}

Runs = Callable[[str], list[list[dict]]]


def push_runs(commit: str) -> list[list[dict]]:
    """Return the jobs of each CI run of `commit`'s push to `main`."""
    path = f"actions/workflows/{railway_deploy.WORKFLOW}/runs?branch=main&event=push&head_sha={commit}"
    return [railway_deploy.run_jobs(run["id"]) for run in railway_deploy.github(path)["workflow_runs"]]


def succeeded(runs: list[list[dict]], names: set[str]) -> bool:
    return any(job["name"] in names and job["conclusion"] == "success" for jobs in runs for job in jobs)


def railway_change(commit: str) -> str | None:
    """Return the newest commit of `main` at or before `commit` that changed `.railway/`, None when none did."""
    return git("log", "-1", "--first-parent", "--format=%H", commit, "--", ".railway") or None


def later_bumps(change: str) -> list[str]:
    """Return the version bumps of `main` after `change`, newest first."""
    touched = git("log", "--first-parent", "--format=%H", f"{change}..origin/main", "--", "pyproject.toml").split()
    return [c for c in touched if deploy_changes.version_at(c) != deploy_changes.version_at(f"{c}^")]


def applied(change: str, runs: Runs) -> bool:
    """Return whether the `.railway/` change `change` was applied to Railway."""
    if succeeded(runs(change), APPLYING_JOBS):
        return True
    return any(succeeded(runs(bump), {railway_deploy.DEPLOY_JOB}) for bump in later_bumps(change))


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
    Return the newest commit of `candidates` that is green with its `.railway/` applied, None when none is.

    A commit whose last deploy `failed` says failed is passed over: the hour's rule, never a person's.
    """
    verdicts: dict[str, bool] = {}
    for commit in candidates(history, deployed):
        change = railway_change(commit)
        if change is not None and change not in verdicts:
            verdicts[change] = applied(change, runs)
        if change is not None and not verdicts[change]:
            log(f"passed over {commit}: its `.railway/` change {change} is not applied")
        elif not any(railway_deploy.ci_green(jobs) for jobs in runs(commit)):
            log(f"passed over {commit}: its CI on main is not green, still runs or never ran")
        elif failed(commit):
            log(f"passed over {commit}: its last deploy failed; the hour does not try it again")
        else:
            return commit
    return None


def failed_deploys(history: list[str], deployed: str | None, runs: Runs) -> Callable[[str], bool]:
    """Return whether the last deploy of a commit the hour may choose failed (`deploy_schedule.last_failed`)."""
    commits = candidates(history, deployed)
    if not commits:
        return never
    deploys = deploy_schedule.deploy_jobs(commits[-1])  # the oldest: no deploy of any is older than it
    return lambda commit: deploy_schedule.last_failed(commit, [job for jobs in runs(commit) for job in jobs], deploys)


def own_run() -> int | None:
    """Return this workflow run's id, which GitHub gives every job (`GITHUB_RUN_ID`)."""
    run = os.environ.get("GITHUB_RUN_ID")
    return int(run) if run else None


def summary(line: str) -> None:
    """Say `line` in the log and in the run's summary."""
    print(f"deploy_choice: {line}", file=sys.stderr)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(path).open("a", encoding="utf-8") as file:
            file.write(f"{line}\n\n")


def main(args: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--environment", choices=railway_config.VERSION_URLS, default="production")
    parser.add_argument("--scheduled", action="store_true", help="the hourly run: wait for the group, skip failures")
    options = parser.parse_args(args)
    if options.scheduled and (jobs := deploy_schedule.open_group_jobs(own_run())):
        summary(f"Nothing to deploy this hour: {', '.join(jobs)} of the deploys' group runs or waits.")
        print("sha=")
        return 0
    history = git("rev-list", "--first-parent", "origin/main").split()
    deployed = railway_config.deployed_sha(railway_config.VERSION_URLS[options.environment])
    runs: dict[str, list[list[dict]]] = {}

    def cached_runs(commit: str) -> list[list[dict]]:
        if commit not in runs:
            runs[commit] = push_runs(commit)
        return runs[commit]

    failed = failed_deploys(history, deployed, cached_runs) if options.scheduled else never
    where = f"{options.environment} runs {deployed}" if deployed else "the API does not say what it runs"
    commit = choose(
        history, deployed, cached_runs, lambda line: print(f"deploy_choice: {line}", file=sys.stderr), failed
    )
    if commit is None:
        summary(
            f"Nothing to deploy: {where}, and no commit of main after it is green with its `.railway/` applied"
            + (", its last deploy not failed." if options.scheduled else ".")
        )
    else:
        summary(f"Deploying `{commit}`, the newest green commit of main: {where}.")
    print(f"sha={commit or ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
