"""
scripts/deploy_schedule.py: what the hourly `Deploy` checks before it chooses (`docs/spec/upgrades.md`, Deploys).

It does nothing while a job of the deploys' group runs or waits, and never tries again a commit whose last deploy failed.
"""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("deploy_schedule", SCRIPTS / "deploy_schedule.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


deploy_schedule = load_script()
COMMIT = "0123456789abcdef0123456789abcdef01234567"
OWN_RUN = 7


def job(name: str, status: str = "completed", conclusion: str | None = None, completed_at: str = "") -> dict:
    return {"name": name, "status": status, "conclusion": conclusion, "completed_at": completed_at}


@pytest.mark.parametrize(
    ("run_status", "run_id", "jobs", "expected"),
    [
        ("in_progress", 1, [job("lint"), job("deploy", "queued")], ["deploy"]),  # a version bump's, about to run
        ("in_progress", 1, [job("railway-apply", "waiting")], ["railway-apply"]),  # waiting for the group
        ("in_progress", 2, [job("choose"), job(f"deploy {COMMIT}", "in_progress")], [f"deploy {COMMIT}"]),
        ("in_progress", 1, [job("lint", "in_progress"), job("deploy", "completed", "skipped")], []),
        ("in_progress", 2, [job("choose", "in_progress")], []),  # another hour's run, not in the group yet
        ("in_progress", OWN_RUN, [job(f"deploy {COMMIT}", "queued")], []),  # this run's own
        ("completed", 1, [job("deploy", "queued")], []),
    ],
)
def test_busy_while_a_job_of_the_group_runs_or_waits(
    run_status: str, run_id: int, jobs: list[dict], expected: list[str]
) -> None:
    runs = [{"id": run_id, "status": run_status}]
    assert deploy_schedule.busy(runs, lambda _run: jobs, OWN_RUN) == expected


@pytest.mark.parametrize(
    ("ci_jobs", "deploy_jobs", "expected"),
    [
        ([job("deploy", conclusion="failure", completed_at="2026-12-20T10:00:00Z")], [], True),
        # failed by the hour, then deployed by hand: the last one counts
        (
            [],
            [
                job(f"deploy {COMMIT}", conclusion="failure", completed_at="2026-12-20T10:00:00Z"),
                job(f"deploy {COMMIT[:7]}", conclusion="success", completed_at="2026-12-20T11:00:00Z"),
            ],
            False,
        ),
        (
            [job("deploy", conclusion="success", completed_at="2026-12-20T10:00:00Z")],
            [job(f"deploy {COMMIT[:12]}", conclusion="timed_out", completed_at="2026-12-20T11:00:00Z")],
            True,
        ),
        # a canceled or skipped job deployed nothing; another commit's failure is not this one's
        (
            [
                job("deploy", conclusion="skipped"),
                job("lint", conclusion="failure", completed_at="2026-12-20T09:00:00Z"),
            ],
            [
                job(f"deploy {COMMIT}", conclusion="cancelled", completed_at="2026-12-20T10:00:00Z"),
                job("deploy fedcba9876", conclusion="failure", completed_at="2026-12-20T11:00:00Z"),
            ],
            False,
        ),
    ],
)
def test_last_failed_is_the_last_ended_deploy_of_the_commit(
    ci_jobs: list[dict],
    deploy_jobs: list[dict],
    expected: bool,  # noqa: FBT001
) -> None:
    assert deploy_schedule.last_failed(COMMIT, ci_jobs, deploy_jobs) is expected
