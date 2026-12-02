"""
Write the figures the site's proof section shows to `site/src/data/facts.json`, read from the repository.

`uv run python scripts/site_facts.py` reads the fact version (the root `pyproject.toml`), the date of the repository's
first commit and the days since, the commits on `main`, and, when `GITHUB_TOKEN` (or `GH_TOKEN`) is set, the merged
pull requests opened by fact's GitHub App. It never estimates: a figure it cannot read (no token, a shallow clone, no
`main`) is left out of the file, never written as 0, and the page omits it. `site/src/data/facts.schema.json`
describes the file.
"""

import argparse
import json
import os
import subprocess
import tomllib
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "site" / "src" / "data" / "facts.json"
# The repository on GitHub and fact's GitHub App (its bot commits as `sofact-dev[bot]`)
GITHUB_REPO = "Kahncode/fact"
APP_SLUG = "sofact-dev"
MAIN_REFS = ("origin/main", "main")


def git(repo: Path, *args: str) -> str | None:
    """Run git in `repo`; its output stripped, or None when it fails."""
    result = subprocess.run(  # noqa: S603
        ["git", "-C", str(repo), *args],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip() if result.returncode == 0 else None


def fact_version(repo: Path) -> str:
    with (repo / "pyproject.toml").open("rb") as file:
        return tomllib.load(file)["project"]["version"]


def main_ref(repo: Path) -> str | None:
    """Pick the first of `origin/main` and `main` that exists, so a fresh clone and a local checkout both count `main`."""
    return next((ref for ref in MAIN_REFS if git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")), None)


def history_facts(repo: Path, today: date) -> dict[str, str | int]:
    """Read the first commit's date, the days since and the commits on `main`; none from a shallow clone or no `main`."""
    ref = main_ref(repo)
    if ref is None or git(repo, "rev-parse", "--is-shallow-repository") != "false":
        return {}
    roots = git(repo, "log", "--max-parents=0", "--format=%aI", ref)
    count = git(repo, "rev-list", "--count", ref)
    if not roots or count is None:
        return {}
    first = min(date.fromisoformat(line[:10]) for line in roots.splitlines())
    return {
        "first_commit": first.isoformat(),
        "days_since_first_commit": (today - first).days,
        "commits_on_main": int(count),
    }


def merged_pull_requests_by_fact(token: str, repo: str = GITHUB_REPO, app: str = APP_SLUG) -> int:
    """Count the merged pull requests of `repo` opened by the GitHub App `app` (GitHub's search, `total_count`)."""
    query = urllib.parse.urlencode({"q": f"repo:{repo} is:pr is:merged author:app/{app}", "per_page": "1"})
    request = urllib.request.Request(
        f"https://api.github.com/search/issues?{query}",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
        body = json.load(response)
    if body.get("incomplete_results"):
        msg = "GitHub's search returned incomplete results; run again"
        raise RuntimeError(msg)
    return int(body["total_count"])


def collect(repo: Path, today: date, token: str | None) -> dict[str, str | int]:
    """Every figure that can be read, in a fixed key order; the ones that cannot be are absent."""
    facts: dict[str, str | int] = {"fact_version": fact_version(repo), "as_of": today.isoformat()}
    facts |= history_facts(repo, today)
    if token:
        facts["merged_pull_requests_by_fact"] = merged_pull_requests_by_fact(token)
    return facts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip().split("\n\n")[0])
    parser.add_argument("--repo", type=Path, default=ROOT, help=argparse.SUPPRESS)
    parser.add_argument("--output", type=Path, default=OUTPUT, help=argparse.SUPPRESS)
    parser.add_argument("--today", type=date.fromisoformat, default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    facts = collect(args.repo, args.today or date.today(), token)  # noqa: DTZ011 - a calendar date
    args.output.write_text(json.dumps(facts, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {args.output}: {', '.join(facts)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
