"""
Run `railway config <args>` against `.railway/railway.py` with the SDK of the `deploy` dependency group.

The Railway CLI evaluates `.railway/railway.py` with the `python3` on PATH, which outside a virtual environment (and
on Windows, where uv's environments have no `python3`) cannot import `railway_sdk`. This puts this interpreter's
packages on `PYTHONPATH` for it:

    uv run --group deploy python scripts/railway_config.py plan
    uv run --group deploy python scripts/railway_config.py apply

Everything after the script's name goes to `railway config` unchanged. The CLI must be logged in and linked to the
`fact` project's `production` environment (`docs/guides/deploy-railway.md`, The Railway project).

The file holds configuration only: a plan or an apply from here deploys nothing, as no source names a branch or a
commit. A deploy applies it before its code (`scripts/railway_apply.py`). `deployed_sha` reads the commit the API runs.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import urllib.request
from pathlib import Path

# Where each Railway environment's API says what it runs: the environments that can be deployed to
VERSION_URLS = {"production": "https://api.sofact.dev/api/v1/version"}
VERSION_URL = VERSION_URLS["production"]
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


def main(args: list[str], folder: Path | None = None) -> int:
    """Run `railway config <args>` in `folder`, a checkout (none: the current folder); return its exit code."""
    railway = shutil.which("railway")
    if railway is None:
        print("railway: not on PATH (npm i -g @railway/cli)", file=sys.stderr)
        return 1
    packages = sysconfig.get_path("purelib")
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(p for p in (packages, os.environ.get("PYTHONPATH")) if p),
    }
    return subprocess.run([railway, "config", *args], env=env, cwd=folder, check=False).returncode  # noqa: S603


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
