"""
Deploy a version bump of `main` to Railway: what CI's `deploy` job runs (`deploy-railway.md`).

    uv run --group deploy python scripts/railway_deploy.py <commit>

The deploys share one concurrency group, where GitHub keeps one job running and one pending, and cancels the pending one
when another queues: a version bump's deploy can be canceled before it starts. So each run deploys the newest of
`<commit>` (the push) and every version bump whose `deploy` job was canceled with the rest of its CI green
(`lost_deploys`); one no later bump follows is deployed by the hourly deploy, as any green commit of `main`. A commit
older than the one the API runs is not deployed: two pushes whose CI ended out of order never deploy the older one last.

`put_in_place` is the one step that puts a commit in place, the `Deploy` workflow's too (`scripts/manual_deploy.py`).
Moving forward, it plans and checks the commit's `.railway/` before anything is changed (`scripts/railway_apply.py`),
then applies it and deploys the code; going back, it deploys the code alone. When the upgrade from the commit the API
runs is breaking, both go inside one (`scripts/breaking_deploy.py`): every open run is stopped first, once, and the
upgrade is withdrawn when either fails.

The code is deployed (`railway redeploy --commit`) to `api`, and to each service of `IMAGE_SOURCES` when
what their image is built from changed since the commit the API runs (or the API cannot say), and it waits until the API
runs it (`GET /api/v1/version`), so the next job in the group starts from it. Only then is it deployed to `foreman`,
whose code needs the schema `api`'s pre-deploy migrates to. Last, it sets Supabase's sign-in emails to the commit's
(`scripts/supabase_deploy.py`). These last two steps (`finish`) also run when the API already runs that very commit, so
running a job again finishes it; never over a later commit, which they would undo. The apply alone
deploys nothing: `.railway/railway.py` names no commit. Needs `RAILWAY_TOKEN`, `SUPABASE_ACCESS_TOKEN` and
`SUPABASE_PROJECT_REF`, and `GITHUB_TOKEN` (`actions: read`, `pull-requests: read`) and `GITHUB_REPOSITORY` to compare
commits and read CI's runs and the PRs' plans, in a clone with `main`'s history.
"""

import argparse
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import breaking_deploy
import railway_apply
import railway_config
import supabase_deploy
from deploy_repository import git, github

WAIT_SECONDS = 20 * 60
POLL_SECONDS = 15
WORKFLOW = "ci.yaml"
DEPLOY_JOB = "deploy"
# Jobs a version bump's green CI does not need: the deploy itself, and the Windows tests'
# shards (`test-windows (1/5)`...), which the deploy does not wait on (nor on `ci-ok`, which fails with them)
NOT_CI = {DEPLOY_JOB, "ci-ok"}
NOT_CI_PREFIX = "test-windows"
RECENT_RUNS = 30
# The services that run the deployed commit's code: deployed at every deploy. The API goes first: its
# pre-deploy migrates the database, which the foreman's new code needs and the foreman neither does nor waits for
FOREMAN = "foreman"
EVERY_BUMP = ("api", FOREMAN)
# The services deployed only when what their image is built from changed since the commit the API runs: `temporal`
# runs Temporal's server, whose restart drops every worker's connection;
# `temporal-ui` and `cloudflared` are a pinned image each, built from their Dockerfile alone; `deploy-cron` runs scripts
IMAGE_SOURCES = {
    "temporal": ("docker/temporal.Dockerfile", "deploy/temporal"),
    "temporal-ui": ("docker/temporal-ui.Dockerfile",),
    "cloudflared": ("docker/cloudflared.Dockerfile",),
    "deploy-cron": ("docker/deploy-cron.Dockerfile", "scripts"),
}


def compare(base: str, head: str) -> str:
    """Return GitHub's status of `head` against `base`: `ahead`, `behind`, `identical` or `diverged`."""
    return github(f"compare/{base}...{head}")["status"]


def should_deploy(commit: str, deployed: str | None, status: Callable[[str, str], str]) -> bool:
    """Return whether `commit` goes out: not when the API already runs it or a commit after it."""
    if deployed is None:
        return True  # the API says nothing usable: deploying is how it gets back
    return status(deployed, commit) in {"ahead", "diverged"}


def run_jobs(run_id: int) -> list[dict]:
    """Return the jobs of a CI run, each one's latest attempt."""
    return github(f"actions/runs/{run_id}/jobs?per_page=100")["jobs"]


def ci_green(jobs: list[dict]) -> bool:
    """Return whether every job a deploy waits on passed, or was skipped (`site`, on a push not touching it)."""
    ci = [job for job in jobs if job["name"] not in NOT_CI and not job["name"].startswith(NOT_CI_PREFIX)]
    conclusions = {job["conclusion"] for job in ci}
    return "success" in conclusions and conclusions <= {"success", "skipped"}


def lost_deploys(runs: list[dict], jobs: Callable[[int], list[dict]]) -> list[str]:
    """
    Return the commits of `runs` (CI's push runs on `main`) whose `deploy` job was canceled, every other job green.

    Only a version bump has a `deploy` job that is not skipped. One still queued deploys itself; one canceled while
    pending (another job queued in the group) is what this returns, for the job running now to deploy.
    """
    lost = []
    for run in runs:
        found = jobs(run["id"])
        deploy = next((job for job in found if job["name"] == DEPLOY_JOB), None)
        if deploy is None or deploy["conclusion"] != "cancelled":  # GitHub spells the conclusion this way
            continue
        if ci_green(found):
            lost.append(run["head_sha"])
    return lost


def newest(commits: list[str], history: list[str]) -> str | None:
    """Return the newest of `commits` in `history` (`main`'s commits, newest first), or None when none is in it."""
    on_main = set(commits)
    return next((commit for commit in history if commit in on_main), None)


def recent_lost_deploys() -> list[str]:
    """Return the version bumps of `main` whose deploy was canceled, among CI's recent push runs."""
    runs = github(f"actions/workflows/{WORKFLOW}/runs?branch=main&event=push&per_page={RECENT_RUNS}")["workflow_runs"]
    return lost_deploys(runs, run_jobs)


def services_to_deploy(changed: Callable[[tuple[str, ...]], bool]) -> list[str]:
    """Return the services a version bump deploys: `EVERY_BUMP`, then each of `IMAGE_SOURCES` whose sources changed."""
    return [*EVERY_BUMP, *(name for name, sources in IMAGE_SOURCES.items() if changed(sources))]


def changed_since(deployed: str | None, commit: str) -> Callable[[tuple[str, ...]], bool]:
    """Return whether paths differ between `deployed` and `commit`: True when the API cannot say what it runs."""

    def changed(paths: tuple[str, ...]) -> bool:
        if deployed is None:
            return True
        try:
            return bool(git("diff", "--name-only", deployed, commit, "--", *paths))
        except subprocess.CalledProcessError:
            return True  # `deployed` is not in this clone's history

    return changed


def redeploy(services: list[str], commit: str) -> int:
    """Deploy `commit` to each of `services`, a build of its own each; return the first failing exit code, else 0."""
    for name in services:
        print(f"railway_deploy: deploying {commit} to {name}")
        command = ["railway", "redeploy", "--service", name, "--commit", commit, "--yes"]
        if code := subprocess.run(command, check=False).returncode:  # noqa: S603 - the CLI from PATH
            print(f"railway_deploy: deploying {name} failed ({code})", file=sys.stderr)
            return code
    return 0


def wait_for(commit: str, deployed: Callable[[], str | None], clock: Callable[[], float] = time.monotonic) -> bool:
    """Return True once the API runs `commit`, False after `WAIT_SECONDS`."""
    end = clock() + WAIT_SECONDS
    while clock() < end:
        if deployed() == commit:
            return True
        time.sleep(POLL_SECONDS)
    return False


def finish(commit: str) -> int:
    """
    Do what is left once the API runs `commit`: deploy the foreman, then set the Supabase emails; an exit code.

    A job run again on a commit the API already runs does it again, as it cannot tell which of the two had failed.
    """
    return redeploy([FOREMAN], commit) or supabase_deploy.send_emails(commit)


def deploy(commit: str, deployed: str | None, version_url: str = railway_config.VERSION_URL) -> int:
    """
    Deploy `commit` over `deployed`, wait until the API runs it, then `finish`; an exit code.

    It deploys the services the commit changes, the foreman last; a failed step stops there, so the foreman never runs
    a commit whose migrations the API's deploy did not make.

    `RAILWAY_TOKEN` decides the environment (a project token is of one); `version_url` is that environment's API.
    """
    services = [name for name in services_to_deploy(changed_since(deployed, commit)) if name != FOREMAN]
    if code := redeploy(services, commit):
        return code
    if not wait_for(commit, lambda: railway_config.deployed_sha(version_url)):
        print(f"railway_deploy: the API does not run {commit} after {WAIT_SECONDS // 60} min", file=sys.stderr)
        return 1
    print(f"railway_deploy: the API runs {commit}")
    return finish(commit)


def put_in_place(commit: str, deployed: str | None, version_url: str, history: list[str]) -> int:
    """
    Put `commit` in place of `deployed`, inside a breaking upgrade when it is one; an exit code.

    Forward, its `.railway/` is applied first; going back, never, so an old commit cannot revert the configuration.
    """
    if not railway_apply.forward(commit, deployed, history):
        print(f"railway_deploy: {commit} is not known to come after what runs: .railway/ is not applied")
        return breaking_deploy.held(commit, deployed, version_url, lambda: deploy(commit, deployed, version_url))
    try:
        with railway_apply.planned(commit, deployed, history) as apply:
            return breaking_deploy.held(
                commit, deployed, version_url, lambda: apply() or deploy(commit, deployed, version_url)
            )
    except railway_apply.ConfigurationError as error:
        print(f"railway_deploy: not deployed, nothing was changed: {error}", file=sys.stderr)
        return 1


def main(args: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("commit", help="the pushed version bump")
    options = parser.parse_args(args)
    history = git("rev-list", "--first-parent", "origin/main").split()
    commit = newest([options.commit, *recent_lost_deploys()], history)
    if commit is None:
        print(f"railway_deploy: {options.commit} is not on main; nothing to deploy")
        return 0
    if commit != options.commit:
        print(f"railway_deploy: deploying {commit}, a version bump whose deploy was canceled")
    deployed = railway_config.deployed_sha()
    if deployed == commit:
        # a job run again after its foreman's deploy or its emails failed
        print(f"railway_deploy: the API already runs {commit}; deploying the foreman and setting its emails")
        return finish(commit)
    if not should_deploy(commit, deployed, compare):
        print(f"railway_deploy: the API runs a commit after {commit}; nothing to deploy")
        return 0
    return put_in_place(commit, deployed, railway_config.VERSION_URL, history)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
