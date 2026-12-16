"""
What a push to `main` asks CI to do on Railway (`.github/workflows/ci.yaml`, `docs/guides/deploy-railway.md`).

    python scripts/deploy_changes.py <before> <after> >> "$GITHUB_OUTPUT"

prints two lines, `version=true|false` (the root `pyproject.toml`'s version moved, a patch included: CI deploys the
API) and `railway=true|false` (`.railway/` changed: CI applies the merged PR's plan, unless the deploy applies it).
Both commits must be in the clone. A `before` that is not there (a new branch, the zero SHA) moves nothing: a deploy
is never started on a guess.
"""

import subprocess
import sys
import tomllib

ZERO_SHA = "0" * 40


def git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=False)  # noqa: S603, S607


def version_at(commit: str) -> str | None:
    """Return the version in the root `pyproject.toml` at `commit`, or None when it has none there."""
    shown = git("show", f"{commit}:pyproject.toml")
    if shown.returncode != 0:
        return None
    return tomllib.loads(shown.stdout).get("project", {}).get("version")


def changes(before: str, after: str) -> dict[str, bool]:
    """Return whether the version moved and whether `.railway/` changed from `before` to `after`."""
    if before == ZERO_SHA or git("cat-file", "-e", f"{before}^{{commit}}").returncode != 0:
        return {"version": False, "railway": False}
    old, new = version_at(before), version_at(after)
    railway = git("diff", "--quiet", before, after, "--", ".railway").returncode == 1
    return {"version": new is not None and old != new, "railway": railway}


def main(args: list[str]) -> int:
    if len(args) != 2:  # noqa: PLR2004 - before and after
        print("usage: deploy_changes.py <before> <after>", file=sys.stderr)
        return 2
    for name, value in changes(*args).items():
        print(f"{name}={str(value).lower()}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
