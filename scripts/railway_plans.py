"""
The plans a PR's `Railway plan` runs showed, and whether a push needs a new one (`deploy-railway.md`, Changing the project).

    uv run --no-project python scripts/railway_plans.py >> "$GITHUB_OUTPUT"

prints `unchanged=true` when the PR's `.railway/` change is the one its last approved plan showed, else
`unchanged=false`, and logs why on stderr. It is the `compare` job of `.github/workflows/railway-plan.yaml`, whose
`plan` job, with its approval, is skipped on `true` alone: anything that fails here asks for the approval.

It reads the PR from the event (`GITHUB_EVENT_PATH`), its runs from GitHub (`GITHUB_TOKEN` with `actions: read` and
`pull-requests: read`, `GITHUB_REPOSITORY`) and its change from a clone with the PR's and its base's history. It never
reads a Railway token. A deploy finds the same plan (`railway_apply.pr_plan`). Stdlib only.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))

from deploy_repository import git, github

PLAN_WORKFLOW = "railway-plan.yaml"
# the artifact `railwayapp/config` uploads: a run whose `plan` job was skipped has none
PLAN_ARTIFACT = "railway-plan"
PAGE = 100


def own_commits(pull: dict) -> set[str]:
    """Return the commits of `pull`, its last included (GitHub lists 250 at most)."""
    commits, page = {pull["head"]["sha"]}, 1
    while True:
        found = github(f"pulls/{pull['number']}/commits?per_page={PAGE}&page={page}")
        commits.update(commit["sha"] for commit in found)
        if len(found) < PAGE:
            return commits
        page += 1


def successful_runs(pull: dict) -> list[dict]:
    """
    Return the successful `Railway plan` runs of `pull`, newest first.

    A branch name is used again by another PR, sometimes with the same commits: a run counts when it is on a commit of
    this PR and not older than it.
    """
    branch = quote(pull["head"]["ref"], safe="")
    query = f"event=pull_request&status=success&branch={branch}&per_page={PAGE}"
    runs = github(f"actions/workflows/{PLAN_WORKFLOW}/runs?{query}")["workflow_runs"]
    commits = own_commits(pull) if runs else set()
    return [run for run in runs if run["head_sha"] in commits and run["created_at"] >= pull["created_at"]]


def last_plan(runs: list[dict]) -> tuple[str, int] | None:
    """Return the commit and the artifact of the newest plan `runs` still hold, None without one."""
    for run in runs:
        for artifact in github(f"actions/runs/{run['id']}/artifacts")["artifacts"]:
            if artifact["name"] == PLAN_ARTIFACT and not artifact["expired"]:
                return run["head_sha"], artifact["id"]
    return None


def unchanged(base: str, before: str, after: str) -> bool:
    """
    Return whether the `.railway/` change of a PR to `base` is the same at its commits `before` and `after`.

    Both must hold: it changes the same lines, wherever the base has moved them to, and it changes them at the same
    place, as merging the base into `before` gives `after`'s `.railway/`.
    """
    if _changed_lines(base, before) != _changed_lines(base, after):
        return False
    merged = _merged_tree(before, git("merge-base", base, after))
    return git("ls-tree", merged, ".railway") == git("ls-tree", after, ".railway")


def _changed_lines(base: str, commit: str) -> list[str]:
    diff = git("diff", "--unified=0", git("merge-base", base, commit), commit, "--", ".railway")
    return [line for line in diff.splitlines() if not line.startswith(("index ", "@@ "))]


def _merged_tree(ours: str, theirs: str) -> str:
    """Return the tree of the merge of two commits; a conflict (exit code 1) leaves its markers in the file it is in."""
    command = ["git", "merge-tree", "--write-tree", ours, theirs]
    merge = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
    if merge.returncode > 1:
        merge.check_returncode()
    return merge.stdout.splitlines()[0]


def main() -> int:
    pull = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))["pull_request"]
    plan = last_plan(successful_runs(pull))
    same = plan is not None and unchanged(f"origin/{pull['base']['ref']}", plan[0], pull["head"]["sha"])
    if plan is None:
        reason = "this PR has no approved plan, or it expired"
    else:
        reason = f"the .railway/ change is {'the one' if same else 'not the one'} of the last approved plan, {plan[0]}"
    print(f"railway_plans: {reason}", file=sys.stderr)
    print(f"unchanged={'true' if same else 'false'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
