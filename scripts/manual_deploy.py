"""
Deploy a commit of `main` a person names, an older one included: the `Deploy` workflow (`.github/workflows/deploy.yaml`).

    uv run --no-project python scripts/manual_deploy.py <sha> [--environment production]
        [--allow-api-compat-change] [--chosen]

CI's deploy (`scripts/railway_deploy.py`) only ever moves forward; this is the way back, the way to deploy a commit
that kept the version, and the hourly deploy's (`--chosen`). It deploys the same services the same way (`api` and `sync`, the others when their image
changed), waits until the API runs the commit, and sets Supabase's sign-in emails to the commit's, also when the API
already runs it, so running a failed deploy again finishes it. It never applies `.railway/`: the configuration stays `main`'s.

It refuses a commit that is not on `main`, one whose CI on `main` was not green (a push of only docs has none), one
missing a migration the running version has (its code cannot read that database: there are no downgrades), and, without
`--allow-api-compat-change`, one with a lower `API_COMPAT` (it refuses the calls of the workers still finishing runs on
the newer version). When the API cannot say what it runs, the last two are not checked: the pre-deploy migration still
fails on a database newer than the code, and the version running stays.

`--chosen` says the commit was not named by a person but chosen by `scripts/deploy_choice.py` before this job held the
deploys' concurrency group: once it holds it, a commit the API runs, or one before the commit it runs, is not deployed,
as another deploy went further meanwhile, and nothing is done (its emails were that deploy's).

`--environment` names whose API is asked what it runs (`railway_config.VERSION_URLS`); `RAILWAY_TOKEN`, a project token
of that same environment, is what decides where the commit goes.

When the upgrade is breaking, the deploy goes inside one (`scripts/breaking_deploy.py`): every open run is stopped
first, and the upgrade is withdrawn when the deploy fails.

Nothing holds the commit there: the next hourly deploy or version bump of `main` deploys over it. Needs `RAILWAY_TOKEN`, `SUPABASE_ACCESS_TOKEN`,
`SUPABASE_PROJECT_REF`, `GITHUB_TOKEN` (`actions: read`) and `GITHUB_REPOSITORY`, in a clone with `main`'s history.
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import breaking_deploy
import railway_config
import railway_deploy
import supabase_deploy
from railway_deploy import git

MIGRATIONS = "core/migrations/versions"
API_COMPAT_FILE = "core/src/fact/core/api_compat.py"
API_COMPAT = re.compile(r"^API_COMPAT = (\d+)$", re.MULTILINE)
SHORT_OR_WHOLE_SHA = re.compile(r"[0-9a-f]{7,40}")


def on_main(sha: str, history: list[str]) -> str | None:
    """Return the one commit of `history` that `sha`, short or whole, names; None when none or several."""
    if not SHORT_OR_WHOLE_SHA.fullmatch(sha):
        return None
    found = [commit for commit in history if commit.startswith(sha)]
    return found[0] if len(found) == 1 else None


def passed_ci(commit: str) -> bool:
    """Return whether CI's run of `commit`'s push to `main` was green, as CI's own deploy asks."""
    path = f"actions/workflows/{railway_deploy.WORKFLOW}/runs?branch=main&event=push&head_sha={commit}"
    runs = railway_deploy.github(path)["workflow_runs"]
    return any(railway_deploy.ci_green(railway_deploy.run_jobs(run["id"])) for run in runs)


def migrations(commit: str) -> set[str]:
    return set(git("ls-tree", "-r", "--name-only", commit, "--", MIGRATIONS).splitlines())


def api_compat(commit: str) -> int:
    """Return the `API_COMPAT` `commit` declares, 1 from before it existed (`fact.core.migration_rules`)."""
    try:
        source = git("show", f"{commit}:{API_COMPAT_FILE}")
    except subprocess.CalledProcessError:
        return 1
    found = API_COMPAT.search(source)
    if found is None:
        msg = f"{API_COMPAT_FILE} at {commit} declares no API_COMPAT"
        raise ValueError(msg)
    return int(found[1])


def refusals(commit: str, deployed: str, *, allow_api_compat_change: bool) -> list[str]:
    """Return why `commit` cannot replace `deployed`, the commit the API runs; [] when it can."""
    reasons = []
    if missing := sorted(migrations(deployed) - migrations(commit)):
        names = ", ".join(Path(path).stem for path in missing)
        reasons.append(f"the database has migrations this commit does not know: {names}")
    old, new = api_compat(deployed), api_compat(commit)
    if new < old and not allow_api_compat_change:
        reasons.append(f"API_COMPAT goes back from {old} to {new}: workers finishing runs on {deployed[:12]} may fail")
    return reasons


def refuse(reasons: list[str]) -> int:
    for reason in reasons:
        print(f"manual_deploy: refused: {reason}", file=sys.stderr)
    return 1


def main(args: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("sha", help="a commit of `main`, at least 7 characters")
    parser.add_argument("--environment", choices=railway_config.VERSION_URLS, default="production")
    parser.add_argument("--allow-api-compat-change", action="store_true")
    parser.add_argument("--chosen", action="store_true", help="chosen by deploy_choice.py: never go back")
    options = parser.parse_args(args)
    commit = on_main(options.sha.strip().lower(), git("rev-list", "--first-parent", "origin/main").split())
    if commit is None:
        return refuse([f"{options.sha!r} names no single commit of main"])
    version_url = railway_config.VERSION_URLS[options.environment]
    deployed = railway_config.deployed_sha(version_url)
    if options.chosen and not railway_deploy.should_deploy(commit, deployed, railway_deploy.compare):
        print(
            f"manual_deploy: the API runs {deployed}, not before {commit}: another deploy went further; nothing to do"
        )
        return 0
    if deployed == commit:
        print(f"manual_deploy: the API already runs {commit}; setting its emails")
        return supabase_deploy.send_emails(commit)
    if not passed_ci(commit):
        return refuse([f"CI on main was not green for {commit}, or never ran"])
    if deployed is None:
        print("manual_deploy: the API does not say what it runs: migrations and API_COMPAT are not checked")
    elif reasons := refusals(commit, deployed, allow_api_compat_change=options.allow_api_compat_change):
        return refuse(reasons)
    print(f"manual_deploy: {options.environment} runs {deployed or 'an unknown commit'}; deploying {commit}")
    # a breaking upgrade (a rollback past a migration's head included) stops every open run first
    return breaking_deploy.held(
        commit, deployed, version_url, lambda: railway_deploy.deploy(commit, deployed, version_url)
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
