"""scripts/deploy_cron.py starts `Deploy` only when `main` has a commit to deploy (`docs/spec/upgrades.md`, Deploys)."""

import importlib.util
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("deploy_cron", SCRIPTS / "deploy_cron.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


deploy_cron = load_script()
DEPLOY_RUNS = 100  # the fake's ids of `Deploy` runs start here; CI's are below


class GitHub:
    """GitHub's answers about the runs of CI and `Deploy`: every commit's CI is green, and a `Deploy` run per `deploys`."""

    def __init__(self, history: list[str]) -> None:
        self.history = history
        self.deploys: list[tuple[str, str, str | None]] = []  # the commit, the run's status, its job's conclusion

    def answer(self, path: str) -> dict:
        if found := re.search(r"head_sha=(\w+)", path):
            return {"workflow_runs": [{"id": self.history.index(found[1]), "status": "completed"}]}
        if found := re.match(r"actions/runs/(\d+)/jobs", path):
            return {"jobs": self.jobs(int(found[1]))}
        if "deploy.yaml" in path:
            return {
                "workflow_runs": [{"id": DEPLOY_RUNS + at, "status": run[1]} for at, run in enumerate(self.deploys)]
            }
        return {"workflow_runs": []}

    def jobs(self, run: int) -> list[dict]:
        if run < DEPLOY_RUNS:
            return [{"name": "lint", "conclusion": "success"}]
        commit, status, conclusion = self.deploys[run - DEPLOY_RUNS]
        job = {"name": f"deploy {commit}", "status": status, "conclusion": conclusion}
        return [{**job, "completed_at": "2026-12-31T08:00:00Z"}]


@pytest.fixture
def github(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> GitHub:
    """Return GitHub for a real repository of three commits on `origin/main`, newest first in `history`."""
    folder = tmp_path / "main ü"
    folder.mkdir()
    monkeypatch.chdir(folder)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    subprocess.run([*git, "init", "-q"], check=True)  # noqa: S603
    for message in ("one", "two", "three"):
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", message], check=True)  # noqa: S603
    subprocess.run([*git, "update-ref", "refs/remotes/origin/main", "HEAD"], check=True)  # noqa: S603
    fake = GitHub(deploy_cron.git("rev-list", "origin/main").split())
    monkeypatch.setattr(deploy_cron.deploy_schedule.railway_deploy, "github", fake.answer)
    return fake


@pytest.mark.parametrize(
    ("deployed", "last_deploy", "started"),
    [
        (2, None, 0),  # the newest
        (2, ("completed", "failure"), 1),  # the newest's deploy failed: the one before
        (2, ("in_progress", None), None),  # a deploy runs
        (0, None, None),  # nothing new
    ],
)
def test_starts_deploy_only_with_a_commit_to_deploy(
    github: GitHub,
    monkeypatch: pytest.MonkeyPatch,
    deployed: int,
    last_deploy: tuple[str, str | None] | None,
    started: int | None,
) -> None:
    runs: list[tuple[str, dict]] = []
    monkeypatch.setattr(deploy_cron, "start_workflow", lambda workflow, inputs: runs.append((workflow, inputs)))
    monkeypatch.setattr(deploy_cron.railway_config, "deployed_sha", lambda _url: github.history[deployed])
    if last_deploy:
        github.deploys = [(github.history[0], *last_deploy)]
    deploy_cron.run()
    # `chosen`: the deploy never goes back when another went further meanwhile
    inputs = {"environment": "production", "chosen": "true"}
    assert runs == ([] if started is None else [("deploy.yaml", {**inputs, "sha": github.history[started]})])
