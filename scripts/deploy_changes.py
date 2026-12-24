"""
What a push to `main` asks CI to do on Railway (`.github/workflows/ci.yaml`, `docs/guides/deploy-railway.md`).

    python scripts/deploy_changes.py <before> <after> >> "$GITHUB_OUTPUT"

prints `version=true|false`: whether the root `pyproject.toml`'s version moved, a patch included, so CI deploys the push.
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


def version_moved(before: str, after: str) -> bool:
    """Return whether the version moved from `before` to `after`."""
    if before == ZERO_SHA or git("cat-file", "-e", f"{before}^{{commit}}").returncode != 0:
        return False
    old, new = version_at(before), version_at(after)
    return new is not None and old != new


def main(args: list[str]) -> int:
    if len(args) != 2:  # noqa: PLR2004 - before and after
        print("usage: deploy_changes.py <before> <after>", file=sys.stderr)
        return 2
    print(f"version={str(version_moved(*args)).lower()}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
