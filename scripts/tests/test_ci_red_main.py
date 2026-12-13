"""
scripts/ci_red_main.py files one task per job that failed on `main`, and comments on the open one when there is one.
"""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

SCRIPT = Path(__file__).resolve().parents[1] / "ci_red_main.py"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ci_red_main", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


ci_red_main = load_script()

RUN = {"head_sha": "abc123", "html_url": "https://github.com/o/r/actions/runs/1"}


def job(name: str, conclusion: str) -> dict:
    return {"name": name, "conclusion": conclusion, "html_url": f"https://github.com/o/r/job/{name}"}


def test_a_sharded_job_is_one_task_and_ci_ok_none() -> None:
    jobs = [
        job("test-windows (2/5)", "failure"),
        job("test-windows (4/5)", "timed_out"),
        job("test (1/2)", "success"),
        job("deploy", "failure"),
        job("ci-ok", "failure"),
        job("site", "skipped"),
    ]

    writes = ci_red_main.report(RUN, jobs, [])

    assert [(action, payload["title"]) for action, _, payload in writes] == [
        ("create", "CI: `test-windows` fails on main"),
        ("create", "CI: `deploy` fails on main"),
    ]
    assert writes[0][2]["labels"] == ci_red_main.LABELS


def test_a_job_with_an_open_task_gets_a_comment_not_a_second_task() -> None:
    open_issues = [
        {"number": 7, "title": "CI: `deploy` fails on main"},
        {"number": 8, "title": "CI: `web` fails on main", "pull_request": {}},
    ]

    writes = ci_red_main.report(RUN, [job("deploy", "failure"), job("web", "failure")], open_issues)

    assert [(action, path) for action, path, _ in writes] == [
        ("comment", "issues/7/comments"),
        ("create", "issues"),
    ]
    assert "abc123" in writes[0][2]["body"]
