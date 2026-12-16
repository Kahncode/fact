"""scripts/railway_deploy.py deploys pushes in order, and never loses a version bump whose deploy was canceled."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("railway_deploy", SCRIPTS / "railway_deploy.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


railway_deploy = load_script()
COMMIT = "c" * 40
DEPLOYED = "d" * 40


@pytest.mark.parametrize(
    ("deployed", "status", "expected"),
    [
        (DEPLOYED, "ahead", True),  # the push comes after what runs
        (DEPLOYED, "diverged", True),  # `main` was rewritten: the push is what `main` is now
        (DEPLOYED, "behind", False),  # a later push already deployed: never go back
        (COMMIT, "identical", False),  # a re-run of a deployed push
        (None, "behind", True),  # the API cannot say what it runs
    ],
)
def test_deploys_only_after_what_runs(deployed: str | None, status: str, expected: bool) -> None:  # noqa: FBT001
    assert railway_deploy.should_deploy(COMMIT, deployed, lambda _base, _head: status) is expected


def run_jobs(deploy: str | None, ci: str = "success", windows: str = "success") -> list[dict]:
    """Return a CI run's jobs: `deploy` concluded as given (None: still queued), every CI job as `ci`."""
    return [
        {"name": "changes", "conclusion": "success"},
        {"name": "lint", "conclusion": "success"},
        {"name": "test (1/2)", "conclusion": ci},
        {"name": "site", "conclusion": "skipped"},  # the push did not touch the site
        {"name": "test-windows (1/5)", "conclusion": windows},
        {"name": "ci-ok", "conclusion": "success" if ci == windows == "success" else "failure"},
        {"name": "railway-apply", "conclusion": "skipped"},
        {"name": "deploy", "conclusion": deploy},
    ]


@pytest.mark.parametrize(
    ("jobs", "lost"),
    [
        (run_jobs("cancelled"), True),  # pending, canceled by a job queued after it: the regression
        (run_jobs("cancelled", ci="failure"), False),  # a red CI deploys nothing
        (run_jobs("cancelled", windows="failure"), True),  # the deploy never waits on Windows
        (run_jobs("skipped"), False),  # the push kept the version
        (run_jobs(None), False),  # still pending: it deploys itself
        (run_jobs("success"), False),
        (run_jobs("failure"), False),  # a failed deploy is not retried by itself
    ],
)
def test_finds_cancelled_deploys_of_green_version_bumps(jobs: list[dict], lost: bool) -> None:  # noqa: FBT001
    runs = [{"id": 1, "head_sha": COMMIT}]
    assert railway_deploy.lost_deploys(runs, lambda _run_id: jobs) == ([COMMIT] if lost else [])


def test_deploys_the_newest_bump_on_main() -> None:
    history = ["n" * 40, COMMIT, DEPLOYED]  # newest first
    # an older push's deploy runs after a newer one's was canceled: the newer one goes out
    assert railway_deploy.newest([COMMIT, "n" * 40], history) == "n" * 40
    assert railway_deploy.newest(["x" * 40], history) is None  # not on `main`


@pytest.mark.parametrize(
    ("diff", "expected"),
    [
        ({}, ["api", "sync"]),  # a version bump that changes neither supervisor nor Temporal restarts neither
        ({"deploy/temporal": "deploy/temporal/start.py"}, ["api", "sync", "temporal"]),
        ({"cli": "cli/src/fact/cli/relaunch.py"}, ["api", "sync", "control-worker"]),
        ({"docker/temporal-ui.Dockerfile": "docker/temporal-ui.Dockerfile"}, ["api", "sync", "temporal-ui"]),
        ({"docker/cloudflared.Dockerfile": "docker/cloudflared.Dockerfile"}, ["api", "sync", "cloudflared"]),
    ],
)
def test_deploys_an_image_only_when_its_sources_changed(
    monkeypatch: pytest.MonkeyPatch, diff: dict[str, str], expected: list[str]
) -> None:
    def git(*args: str) -> str:
        return "\n".join(path for source, path in diff.items() if source in args)

    monkeypatch.setattr(railway_deploy, "git", git)
    assert railway_deploy.services_to_deploy(railway_deploy.changed_since(DEPLOYED, COMMIT)) == expected


def test_deploys_every_image_when_the_api_cannot_say_what_it_runs() -> None:
    assert railway_deploy.services_to_deploy(railway_deploy.changed_since(None, COMMIT)) == [
        "api",
        "sync",
        "control-worker",
        "temporal",
        "temporal-ui",
        "cloudflared",
    ]
