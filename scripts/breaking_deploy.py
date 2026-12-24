"""
A breaking upgrade around a hosted deploy (`docs/spec/upgrades.md`, On the hosted factory; `deploy-railway.md`).

    uv run --no-project python scripts/breaking_deploy.py prepare <commit> [--environment production]
    uv run --no-project python scripts/breaking_deploy.py settle <commit> [--environment production]
    uv run --no-project python scripts/breaking_deploy.py withdraw [--environment production]

`held` is the one step every deploy takes around putting a commit in place: CI's `deploy` job (`railway_deploy.py`,
around its apply and its deploy), the `Deploy` workflow (`manual_deploy.py`) and, through the commands above, CI's
`railway-apply` job around its apply (`prepare` before it; `settle` after it, which withdraws unless the API then runs
the commit; `withdraw` when it failed). It decides whether the upgrade from the commit the API runs to `commit` is
breaking, with `fact.core.migration_rules.breaking_between`'s two rules (`API_COMPAT`, the migrations) read from git
(`breaking_reasons`); a commit git cannot read counts as breaking. When it is, it asks the API to prepare the upgrade
(every open run stops, nothing new starts), waits until no run is open, deploys, and withdraws the upgrade when the
deploy fails before the API runs the commit, so the tasks start again on the version still running (a step failing
after it, such as the Supabase emails, leaves the upgrade to the new version). The API carries it out itself when it
starts on the commit, and each project's tasks start again once one of its runners serves the new version. Any other
deploy stops nothing. When the API does not answer, or predates the routes (404), nothing can be prepared and the deploy
goes on: it is how the factory comes back.

The API takes the job's GitHub OIDC token alone (`AUDIENCE`, a fresh one per call: the job needs `id-token: write`),
accepted only for fact's repository, `main` and the deploy's environment. Stdlib only, as the `Deploy` workflow runs it
with `--no-project`.
"""

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

sys.path.insert(0, str(Path(__file__).resolve().parent))

import railway_config

ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "core/src/fact/core/migration_rules.py"  # read as a file: it imports the standard library alone
READ = ("core/migrations/versions", "core/src/fact/core/api_compat.py")  # what the two rules read of a commit
ROUTE = "/api/v1/upgrade/breaking"
AUDIENCE = "fact"  # the API's `github_runners.audience`
WAIT_SECONDS = 20 * 60  # past `upgrade.stop_limit` (10 min), the API has terminated every run still open
POLL_SECONDS = 15
# the waits' clock and pause, replaced by tests
now: Callable[[], float] = time.monotonic
pause: Callable[[float], None] = time.sleep
NOT_FOUND = 404
SERVER_ERROR = 500


class UnreachableError(RuntimeError):
    """The API did not answer, or has no breaking upgrade routes: nothing can be prepared."""


class RefusedError(RuntimeError):
    """The API refused the call: the job's credential, or its body."""


def _rules() -> ModuleType:
    spec = importlib.util.spec_from_file_location("migration_rules", RULES)
    assert spec is not None  # noqa: S101 - a file of this checkout
    assert spec.loader is not None  # noqa: S101
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git(*args: str) -> bytes:
    return subprocess.run(["git", *args], capture_output=True, check=True).stdout  # noqa: S603, S607


def _export(commit: str, folder: Path) -> None:
    """Write what the two rules read of `commit` under `folder`, as in a checkout."""
    for name in _git("ls-tree", "-r", "--name-only", "-z", commit, "--", *READ).decode().split("\0"):
        if name:
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(_git("show", f"{commit}:{name}"))


def breaking_reasons(deployed: str, commit: str) -> list[str]:
    """Return why the upgrade from `deployed` to `commit` is breaking, [] when it is not; unreadable is breaking."""
    try:
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old", Path(tmp) / "new"
            _export(deployed, old)
            _export(commit, new)
            return list(_rules().breaking_between(old, new))
    except (subprocess.CalledProcessError, ValueError, KeyError, SyntaxError) as error:
        return [f"cannot tell from git whether it is breaking ({error.__class__.__name__}: {error})"]


def oidc_token() -> str:
    """Return a GitHub OIDC token of this job for the API (`id-token: write`); RefusedError outside such a job."""
    url, token = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL"), os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if not url or not token:
        msg = "no GitHub OIDC token: the job needs the permission `id-token: write`"
        raise RefusedError(msg)
    request = urllib.request.Request(  # noqa: S310 - GitHub's own URL
        f"{url}&audience={AUDIENCE}", headers={"Authorization": f"Bearer {token}"}
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - GitHub's own URL
            return json.load(response)["value"]
    except (OSError, ValueError, KeyError) as error:
        msg = f"GitHub gave no OIDC token: {error}"
        raise RefusedError(msg) from error


def call(method: str, url: str, body: dict | None = None) -> dict:
    """Return the API's answer to the call; UnreachableError when it gives none, RefusedError when it refuses."""
    data = None if body is None else json.dumps(body).encode()
    headers = {"Authorization": f"Bearer {oidc_token()}", "Content-Type": "application/json"}
    request = urllib.request.Request(url, data=data, method=method, headers=headers)  # noqa: S310 - the API's URL
    try:
        with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310
            return json.load(response)
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")[:300]
        if error.code == NOT_FOUND or error.code >= SERVER_ERROR:
            msg = f"{method} {url} answered {error.code}: {detail}"
            raise UnreachableError(msg) from error
        msg = f"{method} {url} answered {error.code}: {detail}"
        raise RefusedError(msg) from error
    except (OSError, ValueError) as error:
        msg = f"{method} {url}: {error}"
        raise UnreachableError(msg) from error


def api_url(version_url: str) -> str:
    """Return the breaking upgrade's route of the API whose version `version_url` reads."""
    return version_url.removesuffix("/api/v1/version") + ROUTE


def drained(url: str) -> bool:
    """Return True once no run is open, False after `WAIT_SECONDS`; each read moves the upgrade on (terminations)."""
    end = now() + WAIT_SECONDS
    while True:
        try:
            state = call("GET", url)
            print(f"breaking_deploy: {state['open_runs']} run(s) still open")
            if state["open_runs"] == 0:
                return True
        except UnreachableError as error:  # a moment's outage: asked again
            print(f"breaking_deploy: {error}", file=sys.stderr)
        if now() >= end:
            return False
        pause(POLL_SECONDS)


def withdraw(url: str) -> None:
    """Withdraw the upgrade; one that cannot be withdrawn now withdraws itself within the hour."""
    try:
        call("DELETE", url)
        print("breaking_deploy: withdrew the upgrade: the tasks start again on the version still running")
    except (UnreachableError, RefusedError) as error:
        print(f"breaking_deploy: {error}; the upgrade withdraws itself within the hour", file=sys.stderr)


def prepare(commit: str, deployed: str | None, version_url: str) -> str | None:
    """
    Prepare the upgrade to `commit` when it is breaking, and wait until no run is open; return the route to withdraw.

    None: nothing was prepared (not breaking, or the API cannot be asked) and the deploy goes on. RefusedError, or
    TimeoutError once withdrawn: the deploy must not go on.
    """
    if deployed is None:
        print("breaking_deploy: the API does not say what it runs: nothing to prepare")
        return None
    reasons = breaking_reasons(deployed, commit)
    if not reasons:
        print(f"breaking_deploy: the upgrade from {deployed[:12]} to {commit[:12]} is not breaking")
        return None
    print(f"breaking_deploy: the upgrade to {commit[:12]} is breaking: {'; '.join(reasons)}")
    url = api_url(version_url)
    try:
        call("POST", url, {"factory_sha": commit, "reasons": reasons})
    except UnreachableError as error:
        print(f"breaking_deploy: {error}; deploying without preparing", file=sys.stderr)
        return None
    if not drained(url):
        withdraw(url)
        msg = f"runs still open after {WAIT_SECONDS // 60} min"
        raise TimeoutError(msg)
    return url


def carried_out(commit: str) -> str:
    """Return the log line of an upgrade the API carried out as it started on `commit`: what is still to come."""
    return (
        f"breaking_deploy: the API runs {commit[:12]} and carried the upgrade out at its start:"
        " each project's tasks start again once one of its runners serves it"
    )


def held(commit: str, deployed: str | None, version_url: str, step: Callable[[], int]) -> int:
    """Run `step`, the deploy of `commit` over `deployed`, inside a breaking upgrade when it is one; an exit code."""
    try:
        url = prepare(commit, deployed, version_url)
    except (RefusedError, TimeoutError) as error:
        print(f"breaking_deploy: not deployed: {error}", file=sys.stderr)
        return 1
    code = step()
    if code and url is not None:
        if railway_config.deployed_sha(version_url) == commit:  # it failed after the commit was in place (emails)
            print(carried_out(commit))
        else:
            withdraw(url)
    return code


def main(args: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("action", choices=["prepare", "settle", "withdraw"])
    parser.add_argument("commit", nargs="?", help="the commit the deploy may put in place (prepare, settle)")
    parser.add_argument("--environment", choices=railway_config.VERSION_URLS, default="production")
    options = parser.parse_args(args)
    version_url = railway_config.VERSION_URLS[options.environment]
    if options.action == "withdraw":
        withdraw(api_url(version_url))
        return 0
    if options.commit is None:
        parser.error(f"{options.action} needs the commit")
    if options.action == "prepare":
        return held(options.commit, railway_config.deployed_sha(version_url), version_url, lambda: 0)
    return settle(options.commit, version_url)


def settle(commit: str, version_url: str) -> int:
    """After an apply: withdraw an open upgrade unless the API comes to run `commit`, which Railway may deploy."""
    url = api_url(version_url)
    try:
        if not call("GET", url)["open"]:
            return 0
    except (UnreachableError, RefusedError) as error:
        print(f"breaking_deploy: {error}", file=sys.stderr)
        return 0
    end = now() + WAIT_SECONDS
    while railway_config.deployed_sha(version_url) != commit:
        if now() >= end:
            print(f"breaking_deploy: the API does not run {commit[:12]}: nothing was deployed")
            withdraw(url)
            return 0
        pause(POLL_SECONDS)
    print(carried_out(commit))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
