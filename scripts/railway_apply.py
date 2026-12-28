"""
Apply `.railway/` as part of a deploy, never a destructive change no PR showed (`deploy-railway.md`, Changing the project).

A deploy that moves the API forward (`forward`) applies `.railway/railway.py` as of the commit it deploys, before its
code (`railway_deploy.put_in_place`). `planned` plans it afresh from a checkout of that commit, against the environment
as it is now, so several PRs' changes waiting for one deploy are one plan and none is stale. Before anything is
changed, each destructive change of that plan (a deleted resource or variable, a volume's move) must be in the plan
some merged PR showed (`Railway plan`, `.github/workflows/railway-plan.yaml`), among the PRs that changed `.railway/`
since the commit the API runs; otherwise it raises `ConfigurationError`. The apply then takes that very plan
(`railway config apply --plan`), which Railway refuses when the environment changed since: what was checked is what is
applied.

A PR's plan is compared change by change (`differences`), never as a whole: a delete by what it deletes, any other
change by each value it moves, from what to what. Stdlib only: the `Deploy` workflow's `choose` job imports it with
`--no-project`.
"""

import io
import json
import sys
import tempfile
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import railway_config
import railway_plans
from deploy_repository import download, git, github

# the file of a plan's artifact: a plan as `railway config plan --out` writes it
PLAN_FILE = "railway-plan.json"
# How many of the newest `.railway/` changes may have shown a destructive one when the running commit is unknown
RECENT_CHANGES = 10


class ConfigurationError(RuntimeError):
    """`.railway/` cannot be planned, or its plan destroys something no merged PR's plan showed: nothing was changed."""


def forward(commit: str, deployed: str | None, history: list[str]) -> bool:
    """
    Return whether deploying `commit` over `deployed` moves forward on `history` (`main`'s commits, newest first).

    When the API cannot say what it runs, or runs a commit `main` no longer has: whether `commit` holds `main`'s newest
    `.railway/`, so that applying it reverts nothing.
    """
    if deployed in history:
        return history.index(commit) < history.index(deployed)
    return not railway_changes(f"{commit}..origin/main")


def railway_changes(*revisions: str) -> list[str]:
    """Return the commits of `main` in `revisions` that changed `.railway/`, newest first."""
    return git("log", "--first-parent", "--format=%H", *revisions, "--", ".railway").split()


def differences(change: dict) -> set[str]:
    """
    Return what `change`, one of a plan's, does: what it deletes, or each value it moves from what to what.

    The Railway CLI (`src/iac/change_set.rs`) gives a deletion `previous`, an update `after`, and a creation neither,
    at the path its deletion has: a creation stands for itself alone, so showing it never confirms the deletion.
    """
    if "previous" in change:
        return {json.dumps([change["path"]])}
    if "after" in change:
        return _moved(change["path"], change.get("before"), change["after"])
    return {json.dumps(change, sort_keys=True)}


def _moved(path: str, before: object, after: object) -> set[str]:
    if before == after:
        return set()
    old, new = ({} if side is None else side for side in (before, after))
    if isinstance(old, dict) and isinstance(new, dict) and (old or new):
        return {found for key in {*old, *new} for found in _moved(f"{path}.{key}", old.get(key), new.get(key))}
    return {json.dumps([path, before, after], sort_keys=True)}


def pr_plan(change: str) -> dict | None:
    """
    Return the plan the merged PR of `change`, a commit of `main`, showed for what it merged; None without one.

    It is the PR's last approved plan, when the run at the PR's last commit succeeded: that run showed it, or skipped
    `plan` because the `.railway/` change was still that plan's (`railway_plans`). Merged while a new plan waited for
    its approval, the PR has none.
    """
    for pull in github(f"commits/{change}/pulls"):
        if not pull["merged_at"] or pull["merge_commit_sha"] != change:
            continue
        runs = railway_plans.successful_runs(pull)
        if not any(run["head_sha"] == pull["head"]["sha"] for run in runs):
            continue
        if plan := railway_plans.last_plan(runs):
            content = download(f"actions/artifacts/{plan[1]}/zip")
            return json.loads(zipfile.ZipFile(io.BytesIO(content)).read(PLAN_FILE))
    return None


def unreviewed(plan: dict, changes: list[str]) -> list[str]:
    """Return the summaries of `plan`'s destructive changes that no plan of the PRs behind `changes` showed."""
    waiting = [change for change in plan["changeSet"]["changes"] if change.get("severity") == "destructive"]
    shown: set[str] = set()
    for commit in changes:
        if all(differences(change) <= shown for change in waiting):
            break
        reviewed = pr_plan(commit)
        if reviewed is None:
            print(f"railway_apply: no plan of a merged PR for the `.railway/` change {commit}")
        elif reviewed["environmentId"] == plan["environmentId"]:
            shown.update(*(differences(change) for change in reviewed["changeSet"]["changes"]))
    return [change["summary"] for change in waiting if not differences(change) <= shown]


@contextmanager
def planned(commit: str, deployed: str | None, history: list[str]) -> Iterator[Callable[[], int]]:
    """
    Plan `commit`'s `.railway/` and check it; yield the step that applies that plan and returns an exit code.

    ConfigurationError, with nothing changed, when it cannot be planned or destroys what no PR's plan showed.
    """
    with tempfile.TemporaryDirectory() as tmp:
        checkout, file = Path(tmp) / "checkout", Path(tmp) / PLAN_FILE
        git("worktree", "add", "--detach", str(checkout), commit)
        try:
            print(f"railway_apply: planning .railway/ as of {commit}", flush=True)
            if code := railway_config.main(["plan", "--out", str(file)], checkout):
                msg = f"planning .railway/ failed ({code})"
                raise ConfigurationError(msg)
            plan = json.loads(file.read_text(encoding="utf-8"))
            since = [f"{deployed}..{commit}"] if deployed in history else ["-n", str(RECENT_CHANGES), commit]
            if missing := unreviewed(plan, railway_changes(*since)):
                msg = f"no merged PR's plan showed these destructive changes: {'; '.join(missing)}"
                raise ConfigurationError(msg)
            yield lambda: _apply(plan, file, checkout)
        finally:
            git("worktree", "remove", "--force", str(checkout))


def _apply(plan: dict, file: Path, checkout: Path) -> int:
    changes = plan["changeSet"]["changes"]
    if not changes:
        print("railway_apply: Railway's configuration is up to date")
        return 0
    destructive = any(change.get("severity") == "destructive" for change in changes)
    confirm = ["--confirm-destructive"] if destructive else []
    return railway_config.main(["apply", "--plan", str(file), "--yes", *confirm], checkout)
