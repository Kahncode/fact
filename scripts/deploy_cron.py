"""
Start the `Deploy` workflow when `main` has a commit to deploy: the `deploy-cron` service, every hour on Railway.

    python scripts/deploy_cron.py

(`docker/deploy-cron.Dockerfile`, `.railway/railway.py`; `docs/spec/upgrades.md`, Deploys). It decides here and starts
`Deploy` with the commit it chose only when there is one, so an hour with nothing new starts no GitHub job. The commit
is `deploy_choice.choose`'s, the newest green one of `main` after the one the API runs, with two rules a run by hand
does not have (`scripts/deploy_schedule.py`): nothing while a deploy runs or waits, and never a commit whose last
deploy failed. The deploy itself stays in `Deploy`, which holds production's secrets and the deploys' concurrency
group; `chosen` has it check there that no other deploy went further meanwhile.

It clones `main`'s commits alone, without their files, as the image has no `.git`. Needs `git`, `GITHUB_REPOSITORY`
and `GITHUB_TOKEN`: a token of that repository alone, with Actions read and write.
"""

import contextlib
import functools
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import deploy_choice
import deploy_schedule
import railway_config
from deploy_repository import git, start_workflow

ENVIRONMENT = "production"


def clone_history(folder: Path) -> None:
    """Clone the repository's `main` into `folder`, its commits alone."""
    url = f"https://github.com/{os.environ['GITHUB_REPOSITORY']}.git"
    command = ["git", "clone", "--quiet", "--no-checkout", "--filter=tree:0", "--single-branch", "--branch", "main"]
    subprocess.run([*command, url, str(folder)], check=True)  # noqa: S603 - git from PATH


def choose(history: list[str], deployed: str | None) -> str | None:
    """Return the commit to deploy, None when there is none."""
    commits = deploy_choice.candidates(history, deployed)
    if not commits:
        return None
    runs = functools.cache(deploy_choice.push_runs)
    deploys = deploy_schedule.deploy_jobs(commits[-1])  # the oldest: no deploy of any is older than it

    def failed(commit: str) -> bool:
        return deploy_schedule.last_failed(commit, [job for jobs in runs(commit) for job in jobs], deploys)

    return deploy_choice.choose(history, deployed, runs, lambda line: print(f"deploy_cron: {line}"), failed)


def run() -> None:
    """Start `Deploy` with the commit to deploy, in a clone with `main`'s history; do nothing when there is none."""
    if jobs := deploy_schedule.open_group_jobs():
        print(f"deploy_cron: nothing started: {', '.join(jobs)} runs or waits")
        return
    deployed = railway_config.deployed_sha(railway_config.VERSION_URLS[ENVIRONMENT])
    commit = choose(git("rev-list", "--first-parent", "origin/main").split(), deployed)
    if commit is None:
        print(f"deploy_cron: nothing to deploy: {ENVIRONMENT} runs {deployed}")
        return
    start_workflow(deploy_schedule.DEPLOY_WORKFLOW, {"environment": ENVIRONMENT, "sha": commit, "chosen": "true"})
    print(f"deploy_cron: started Deploy with {commit}: {ENVIRONMENT} runs {deployed}")


def main() -> int:
    if missing := [name for name in ("GITHUB_REPOSITORY", "GITHUB_TOKEN") if not os.environ.get(name)]:
        print(f"deploy_cron: {' and '.join(missing)} not set", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as folder:
        clone_history(Path(folder))
        with contextlib.chdir(folder):
            run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
