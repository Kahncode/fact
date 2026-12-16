"""The factory SHA this process runs: half of every build id, and what `GET /api/v1/version` names."""

import os
import re
import subprocess
from pathlib import Path

from fact.core.settings import REPO_ROOT

FACTORY_SHA_VAR = "FACT_FACTORY_SHA"  # the SHA an image was built from, which has no `.git` (`docs/guides/deploy.md`)
UNKNOWN = "unknown"
_SHA = re.compile(r"^[0-9a-f]{40}$")


def factory_sha(root: Path = REPO_ROOT) -> str:
    """Return `FACT_FACTORY_SHA` when set, else the checkout's HEAD SHA, or `unknown` when it is neither."""
    if _SHA.match(pinned := os.environ.get(FACTORY_SHA_VAR, "").strip()):
        return pinned
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"],  # noqa: S607 - git from PATH, as everywhere
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
            stdin=subprocess.DEVNULL,
        )
    except OSError:
        return UNKNOWN
    sha = result.stdout.strip()
    return sha if result.returncode == 0 and _SHA.match(sha) else UNKNOWN
