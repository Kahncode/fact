"""
Deploy a version bump of `main` to Railway: what CI's `deploy` and `railway-apply` jobs run (`deploy-railway.md`).

    uv run --group deploy python scripts/railway_deploy.py [<commit>] [--confirm-destructive]

The jobs share one concurrency group, where GitHub keeps one job running and one pending, and cancels the pending one
when another queues: a version bump's deploy can be canceled before it starts. So each run deploys the newest of
`<commit>` (the `deploy` job's own push) and every version bump whose `deploy` job was canceled with the rest of its
CI green (`lost_deploys`), and a canceled deploy is never lost: the next job in the group picks it up. A commit older
than the one the API runs is not deployed: two pushes whose CI ended out of order never deploy the older one last.

When the upgrade from the commit the API runs is breaking, the apply and the deploy go inside one
(`scripts/breaking_deploy.py`): every open run is stopped first, and the upgrade is withdrawn when either fails.

It applies `.railway/railway.py` (`scripts/railway_config.py`), from the newer checkout of the job's own and that
commit, then deploys that commit (`railway redeploy --commit`) to `api` and `sync`, and to `control-worker`,
`temporal`, `temporal-ui` and `cloudflared` when what their image is built from changed since the commit the API runs (or the API cannot say), and
waits until the API runs it (`GET /api/v1/version`), so the next job in the group starts from it. Last, it sets
Supabase's sign-in emails to the commit's (`scripts/supabase_deploy.py`), also when the API already runs that very
commit, so running a job again finishes it; never over a later commit, whose emails they would undo. The apply alone
deploys nothing: `.railway/railway.py` names no commit. `--confirm-destructive` is passed when the push
changed `.railway/`, a change its PR's plan showed, and holds too when the deployed commit's `.railway/` differs from
the job's; otherwise a destructive plan fails the deploy. Needs `RAILWAY_TOKEN`, `SUPABASE_ACCESS_TOKEN` and
`SUPABASE_PROJECT_REF`, and `GITHUB_TOKEN` (`actions: read`)
and `GITHUB_REPOSITORY` to compare commits and read CI's runs, in a clone with `main`'s history.
"""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import breaking_deploy
import railway_config
import supabase_deploy

WAIT_SECONDS = 20 * 60
POLL_SECONDS = 15
WORKFLOW = "ci.yaml"
DEPLOY_JOB = "deploy"
# Jobs a version bump's green CI does not need: the deploy itself, the `.railway/` apply it replaces, and the Windows
# tests' shards (`test-windows (1/5)`...), which the deploy does not wait on (nor on `ci-ok`, which fails with them)
NOT_CI = {DEPLOY_JOB, "railway-apply", "ci-ok"}
NOT_CI_PREFIX = "test-windows"
RECENT_RUNS = 30
# The services that run the deployed commit's code: deployed at every version bump
EVERY_BUMP = ("api", "sync")
# The services deployed only when what their image is built from changed since the commit the API runs: `temporal`
# runs Temporal's server, whose restart drops every worker's connection, and `control-worker` is a supervisor that
# follows the API's version by itself (`docs/spec/upgrades.md`, Upgrades 6), so only a change to it needs its image;
# `temporal-ui` and `cloudflared` are a pinned image each, built from their Dockerfile alone
IMAGE_SOURCES = {
    "control-worker": ("docker/control-worker.Dockerfile", "cli", "core", "uv.lock", ".python-version"),
    "temporal": ("docker/temporal.Dockerfile", "deploy/temporal"),
    "temporal-ui": ("docker/temporal-ui.Dockerfile",),
    "cloudflared": ("docker/cloudflared.Dockerfile",),
}


def github(path: str) -> dict:
    """Return GitHub's JSON answer to `GET /repos/<this repository>/<path>`."""
    url = f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/{path}"
    request = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
        return json.load(response)


def compare(base: str, head: str) -> str:
    """Return GitHub's status of `head` against `base`: `ahead`, `behind`, `identical` or `diverged`."""
    return github(f"compare/{base}...{head}")["status"]


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()  # noqa: S603, S607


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


def deploy(commit: str, deployed: str | None, version_url: str = railway_config.VERSION_URL) -> int:
    """
    Deploy `commit` over `deployed`, wait until the API runs it, then set its Supabase emails; an exit code.

    It deploys the services the commit changes; the emails are `supabase_deploy`'s, and a failed step sends none.

    `RAILWAY_TOKEN` decides the environment (a project token is of one); `version_url` is that environment's API.
    """
    if code := redeploy(services_to_deploy(changed_since(deployed, commit)), commit):
        return code
    if not wait_for(commit, lambda: railway_config.deployed_sha(version_url)):
        print(f"railway_deploy: the API does not run {commit} after {WAIT_SECONDS // 60} min", file=sys.stderr)
        return 1
    print(f"railway_deploy: the API runs {commit}")
    return supabase_deploy.send_emails(commit)


def main(args: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1])
    parser.add_argument("commit", nargs="?", help="the pushed version bump (the `deploy` job); none to catch up only")
    parser.add_argument("--confirm-destructive", action="store_true")
    options = parser.parse_args(args)
    history = git("rev-list", "--first-parent", "origin/main").split()
    lost = recent_lost_deploys()
    commit = newest([*([options.commit] if options.commit else []), *lost], history)
    if commit is None:
        print("railway_deploy: no version bump to deploy")
        return 0
    if commit != options.commit:
        print(f"railway_deploy: deploying {commit}, a version bump whose deploy was canceled")
    deployed = railway_config.deployed_sha()
    if deployed == commit:
        # a job run again after its emails failed: finish it
        print(f"railway_deploy: the API already runs {commit}; setting its emails")
        return supabase_deploy.send_emails(commit)
    if not should_deploy(commit, deployed, compare):
        print(f"railway_deploy: the API runs a commit after {commit}; nothing to deploy")
        return 0
    confirm = options.confirm_destructive
    head = git("rev-parse", "HEAD")
    if newest([head, commit], history) == commit != head:
        # a newer commit's `.railway/`: applying the job's older one would revert it
        confirm = confirm or bool(git("diff", "--name-only", head, commit, "--", ".railway"))
        git("checkout", "--detach", commit)
    apply = ["apply", "--yes", *(["--confirm-destructive"] if confirm else [])]

    def apply_and_deploy() -> int:
        if code := railway_config.main(apply):
            return code
        return deploy(commit, deployed)

    # a breaking upgrade stops every open run first, and is withdrawn when the apply or the deploy fails
    return breaking_deploy.held(commit, deployed, railway_config.VERSION_URL, apply_and_deploy)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
