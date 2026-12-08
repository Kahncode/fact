"""`report_status`: each run event reaches the task's source as labels, comments, PR links or closing."""

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fact.core.activity_contract import ReportStatusInput, TaskEvent
from fact.core.github import GitHubError
from fact.core.github.client import error_for
from fact.core.settings import ProjectRef, Settings
from fact.core.tasks import TaskStatus
from fact.core.tasks.events import NEEDS_HUMAN, RUNNING, report
from fact.core.types import PRRef
from fact.worker.activities import task_status
from fact.worker.activities.task_status import TaskStatusActivities
from fact.worker.registry import StaticRegistry
from temporalio.exceptions import ApplicationError

KEY = "gh:acme/widget#199"
PR = PRRef(repo="acme/widget", number=3, url="https://github.com/acme/widget/pull/3", head_sha="abc")
PROJECT_FILE = """name: acme
fact: "~0.13"
repositories:
  - full_name: acme/widget
    role: app
{source}workflows:
  default: standard
"""


class FakeSource:
    """Records the write-back calls; the reading half of the protocol is not used by `report`."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []

    async def comment(self, key: str, text: str, marker: str | None = None) -> None:
        del marker
        self.calls.append(("comment", (key, text)))

    async def set_labels(self, key: str, add: list[str], remove: list[str]) -> None:
        self.calls.append(("set_labels", (key, add, remove)))

    async def link_prs(self, key: str, prs: list[PRRef], marker: str | None = None) -> None:
        del marker
        self.calls.append(("link_prs", (key, prs)))

    async def advance_status(self, key: str, status: TaskStatus) -> None:
        self.calls.append(("advance_status", (key, status)))

    async def close(self, key: str) -> None:
        self.calls.append(("close", key))


def _spec(event: TaskEvent, **kw: object) -> ReportStatusInput:
    return ReportStatusInput(run_id="r1", project="acme", task_key=KEY, event=event, **kw)


async def _report(event: TaskEvent, **kw: object) -> list[tuple[str, Any]]:
    source = FakeSource()
    await report(source, _spec(event, **kw))  # type: ignore[arg-type]
    return source.calls


ENDED = ("set_labels", (KEY, [], [RUNNING, NEEDS_HUMAN]))
HELD = ("set_labels", (KEY, [NEEDS_HUMAN], [RUNNING]))


@pytest.mark.parametrize(
    ("event", "kw", "expected"),
    [
        (
            "run_started",
            {"run_url": "http://ui/runs/r1"},
            [
                ("set_labels", (KEY, [RUNNING], [])),
                ("comment", (KEY, "http://ui/runs/r1")),
                ("advance_status", (KEY, TaskStatus.in_progress)),
            ],
        ),
        ("gate_opened", {"detail": "approve the plan"}, [("set_labels", (KEY, [NEEDS_HUMAN], [])), ("comment", None)]),
        ("gate_answered", {}, [("set_labels", (KEY, [], [NEEDS_HUMAN]))]),
        ("prs_opened", {"prs": [PR]}, [("link_prs", (KEY, [PR])), ("advance_status", (KEY, TaskStatus.in_review))]),
        ("merged", {}, [("close", KEY), ENDED]),
        ("completed", {"detail": "gh:acme/widget#570"}, [("comment", None), ("close", KEY), ENDED]),
        ("closed", {"detail": "superseded"}, [HELD, ("comment", None)]),
        ("stopped", {"detail": "superseded"}, [HELD, ("comment", None)]),
    ],
)
async def test_event_reaches_the_source(event: TaskEvent, kw: dict[str, Any], expected: list[tuple[str, Any]]) -> None:
    calls = await _report(event, **kw)
    assert [c[0] for c in calls] == [e[0] for e in expected]
    for call, want in zip(calls, expected, strict=True):
        if want[1] is not None and want[0] != "comment":
            assert call == want
        elif want[0] == "comment":  # wording is free; the run, the URL or the reason must be in it
            text = call[1][1]
            assert "r1" in text or kw.get("detail", "") in text or kw.get("run_url", "") in text


def _project(tmp_path: Path, *, github: bool = True) -> StaticRegistry:
    """Register project `acme`, its checkout in `tmp_path`; its tasks are acme/widget's issues, or it names none."""
    repo = tmp_path / "widget"
    (repo / ".fact").mkdir(parents=True)
    source = "task_source:\n  type: github\n  repo: acme/widget\n" if github else ""
    (repo / ".fact" / "project.yaml").write_text(PROJECT_FILE.format(source=source), encoding="utf-8")
    return StaticRegistry([ProjectRef(name="acme", home="acme/widget", path=repo)])


@pytest.mark.parametrize("case", ["no_task_source", "github_without_app", "no_checkout"])
async def test_activity_is_best_effort_where_nothing_can_be_written(tmp_path: Path, case: str) -> None:
    """A task a source cannot write to, or no source at all, never fails the run's step."""
    if case == "no_checkout":
        registry = StaticRegistry([ProjectRef(name="acme", home="acme/widget")])
    else:
        registry = _project(tmp_path, github=case != "no_task_source")
    settings = Settings(github_app_id=None, github_app_private_key_path=None)
    await TaskStatusActivities(settings, registry=registry).report_status(_spec("merged"))


async def test_activity_refuses_a_broken_project_config(tmp_path: Path) -> None:
    registry = _project(tmp_path)
    (tmp_path / "widget" / ".fact" / "project.yaml").write_text("name: [", encoding="utf-8")
    with pytest.raises(ApplicationError) as err:
        await TaskStatusActivities(Settings(), registry=registry).report_status(_spec("run_started"))
    assert err.value.non_retryable


async def test_a_project_registered_without_a_path_reports_through_the_served_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path)  # writes the checkout's config; the registry below has no path
    reported = []

    async def record(_source: object, spec: object) -> None:
        reported.append(spec)

    monkeypatch.setattr(task_status, "report", record)
    monkeypatch.setattr(task_status, "source_for", lambda *_: object())  # no GitHub App needed
    registry = StaticRegistry([ProjectRef(name="acme", home="acme/widget")])
    activities = TaskStatusActivities(Settings(), registry=registry, checkouts={"acme": tmp_path / "widget"})

    await activities.report_status(_spec("run_started"))

    assert len(reported) == 1


PERMANENT = {404}


def _github_error(status: int, message: str = "", **headers: str) -> GitHubError:
    request = httpx.Request("PATCH", "https://api.github.com/repos/acme/widget/issues/199")
    response = httpx.Response(status, json={"message": message} if message else {}, headers=headers, request=request)
    return error_for(response)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (_github_error(403, "Resource not accessible by integration"), True),
        (_github_error(404, "Not Found"), True),
        (_github_error(403, "", **{"Retry-After": "60"}), False),
        (_github_error(403, "", **{"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1"}), False),
        (_github_error(403, "You have exceeded a secondary rate limit. Please wait a few minutes."), False),
        (_github_error(429, ""), False),
        (_github_error(502, ""), False),
    ],
)
def test_only_a_refusal_for_good_is_permanent(error: GitHubError, expected: bool) -> None:  # noqa: FBT001
    assert task_status.permanent(error) is expected


async def test_a_rate_limited_attempt_waits_at_least_retry_after(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def limited(*_: object) -> None:
        raise _github_error(403, "secondary rate limit", **{"Retry-After": "90"})

    monkeypatch.setattr(task_status, "report", limited)
    monkeypatch.setattr(task_status, "source_for", lambda *_: object())  # no GitHub App needed
    with pytest.raises(ApplicationError) as err:
        await TaskStatusActivities(Settings(), registry=_project(tmp_path)).report_status(_spec("run_started"))
    assert not err.value.non_retryable
    assert err.value.next_retry_delay == timedelta(seconds=90)


@pytest.mark.parametrize("status", [404, 502])
async def test_activity_does_not_retry_a_refusal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: int) -> None:
    permanent = status in PERMANENT

    async def refused(*_: object) -> None:
        msg = "GitHub said no"
        raise GitHubError(msg, status)

    monkeypatch.setattr(task_status, "report", refused)
    monkeypatch.setattr(task_status, "source_for", lambda *_: object())  # no GitHub App needed
    with pytest.raises((ApplicationError, GitHubError)) as err:
        await TaskStatusActivities(Settings(), registry=_project(tmp_path)).report_status(_spec("run_started"))
    assert isinstance(err.value, ApplicationError) == permanent
    if permanent:
        assert err.value.non_retryable  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("event", "calls"),
    [
        ("needs_human", [("labels", {"add": [NEEDS_HUMAN], "remove": []})]),
        ("merged", [("close", {"reason": "completed"}), ("labels", {"add": [], "remove": [NEEDS_HUMAN]})]),
        ("completed", [("close", {"reason": "completed"}), ("labels", {"add": [], "remove": [NEEDS_HUMAN]})]),
    ],
)
async def test_an_internal_task_is_written_through_the_api(
    tmp_path: Path, event: str, calls: list[tuple[str, dict[str, object]]]
) -> None:
    """An internal task has no tracker: its run end writes its row through the API (which keeps a schedule open)."""
    sent: list[tuple[str, bytes]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append((request.url.path, request.content))
        return httpx.Response(200, json={})

    settings = Settings(api_url="http://api")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        activities = TaskStatusActivities(settings, http_client=http, registry=_project(tmp_path))
        spec = ReportStatusInput(run_id="r1", project="acme", task_key="fact:acme/nightly", event=event)
        await activities.report_status(spec)

    assert [(path, json.loads(body)) for path, body in sent] == [
        (f"/api/v1/tasks/fact:acme/nightly/{action}", body) for action, body in calls
    ]


async def test_a_closing_event_hydrates_the_issue_after_closing_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The write-through: once the issue is closed, the mirror re-reads it, so the scheduler sees it closed at once."""
    source = FakeSource()
    order: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        order.append(request.url.raw_path.decode())
        return httpx.Response(200, json={})

    monkeypatch.setattr(task_status, "source_for", lambda *_: source)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        activities = TaskStatusActivities(Settings(api_url="http://api"), http_client=http, registry=_project(tmp_path))
        await activities.report_status(_spec("completed", detail="gh:acme/widget#570"))

    assert ("close", KEY) in source.calls
    assert order == ["/api/v1/tasks/gh:acme/widget%23199/hydrate"]
