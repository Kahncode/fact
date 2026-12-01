"""
Run `railway config <args>` against `.railway/railway.py` with the SDK of the `deploy` dependency group.

The Railway CLI evaluates `.railway/railway.py` with the `python3` on PATH, which outside a virtual environment (and
on Windows, where uv's environments have no `python3`) cannot import `railway_sdk`. This puts this interpreter's
packages on `PYTHONPATH` for it:

    uv run --group deploy python scripts/railway_config.py plan
    uv run --group deploy python scripts/railway_config.py apply

Everything after the script's name goes to `railway config` unchanged. The CLI must be logged in and linked to the
`fact` project's `production` environment (`docs/deploy.md`, The Railway project).

`api` and `sync` build the commit `FACT_DEPLOY_SHA` names (`.railway/railway.py`). Unless it is set, this sets it to
the commit the API runs now (`GET /api/v1/version`), so a plan or an apply from here deploys nothing: only CI's
`deploy` job moves it.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import urllib.request

VERSION_URL = "https://app.sofact.dev/api/v1/version"
DEPLOY_SHA_VAR = "FACT_DEPLOY_SHA"
SHA = re.compile(r"[0-9a-f]{40}")


def deployed_sha(url: str = VERSION_URL) -> str | None:
    """Return the commit the API at `url` runs, or None when it cannot say."""
    try:
        with urllib.request.urlopen(url, timeout=15) as response:  # noqa: S310 - a fixed https URL
            sha = json.load(response).get("factory_sha", "")
    except (OSError, ValueError) as error:
        print(f"railway_config: cannot read {url}: {error}", file=sys.stderr)
        return None
    return sha if SHA.fullmatch(sha) else None


def main(args: list[str]) -> int:
    railway = shutil.which("railway")
    if railway is None:
        print("railway: not on PATH (npm i -g @railway/cli)", file=sys.stderr)
        return 1
    commit = os.environ.get(DEPLOY_SHA_VAR) or deployed_sha()
    if commit is None:
        print(f"railway_config: set {DEPLOY_SHA_VAR} to the commit the API runs", file=sys.stderr)
        return 1
    packages = sysconfig.get_path("purelib")
    env = {
        **os.environ,
        DEPLOY_SHA_VAR: commit,
        "PYTHONPATH": os.pathsep.join(p for p in (packages, os.environ.get("PYTHONPATH")) if p),
    }
    return subprocess.run([railway, "config", *args], env=env, check=False).returncode  # noqa: S603


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
