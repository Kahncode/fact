"""The run input and scripted agent answers the `Standard` workflow tests share."""

from fact.core.project_config import load_project_config
from fact.core.settings import REPO_ROOT
from fact.core.types import PRRef, RepoCheckout, RunInput, Task

REPO = "acme/widget"
KEY = "fact:acme/widget"  # an internal task: no issue to ask on, so a question waits on the inbox
BRANCH = "fact/fact-acme-widget-1"
PR = PRRef(repo=REPO, number=7, url=f"https://github.com/{REPO}/pull/7", head_sha="abc123")
RUN_URL = "http://ui.test/namespaces/default/workflows/run-1"
MET = {"text": "The widget renders", "met": True, "evidence": "test_widget passes"}
UNMET = {"text": "The widget is documented", "met": False, "evidence": "README not updated"}
LOW = {"severity": "low", "file": "widget.py", "line": 3, "message": "name could be clearer"}
HIGH = {"severity": "high", "file": "widget.py", "line": 9, "message": "crashes on empty input"}
CLEAN_REVIEW = {"status": "done", "summary": "looks good", "criteria": [MET], "findings": [LOW]}
LOW_RISK = {
    "status": "done",
    "summary": "low risk",
    "risk": "low",
    "risk_reason": "one tested module",
    "door": "two_way",
    "door_reason": "a revert undoes it",
    "security_findings": [],
}
DESCRIBED = {  # the change described again once CI is green
    "status": "done",
    "title": "feat(widget): the final widget",
    "summary": "Adds the widget, as merged.",
    "assumptions": [],
    "criteria": [MET],
}
REPLY = {"status": "done", "summary": "pushed back", "decision": "reply", "replies": [], "instructions": ""}
# fact's own `classify:` paths (`.fact/project.yaml`), which a run of fact's `Standard` carries
FACT_CLASSIFY = load_project_config(REPO_ROOT).classify
LEARNED = {"status": "done", "title": "feat(widget): widget, documented", "summary": "Adds the widget and its docs."}


def run_input(run_id: str = "run-1") -> RunInput:
    task = Task(key=KEY, id="widget", title="Add a widget")
    repo = RepoCheckout(full_name=REPO, default_branch="main", branch=BRANCH)
    return RunInput(run_id=run_id, project="acme", task=task, repos=[repo], run_url=RUN_URL, classify=FACT_CLASSIFY)


ISSUE = 5


def issue_run_input(run_id: str = "run-1") -> RunInput:
    """Return a run on issue `acme/widget#5`, where a question is asked."""
    task = Task(key=f"gh:{REPO}#{ISSUE}", id=str(ISSUE), title="Add a widget")
    repo = RepoCheckout(full_name=REPO, default_branch="main", branch=f"fact/gh-{ISSUE}")
    return RunInput(run_id=run_id, project="acme", task=task, repos=[repo], run_url=RUN_URL, classify=FACT_CLASSIFY)
