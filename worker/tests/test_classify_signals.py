"""
`classify_signals`: review signals from the PRs' files as GitHub lists them, the API snapshot's diff and the task's state.

GitHub is a mocked API: the PR's files, its base, the merge base and each file's content at a commit. Nothing is read
from the run's workspace, where the agent controls git.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import pytest
from change_set_github import private_key as make_key
from fact.core.change_set_inputs import ClassifySignalsInput
from fact.core.classification import ChangedPath, ClassifySignal
from fact.core.github import GitHubApp
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.core.types import PRRef
from fact.worker.activities import classify
from fact.worker.activities.classify import ClassifyActivities, matches, removes_or_changes
from fact.worker.registry import StaticRegistry
from temporalio.exceptions import ApplicationError

REPO = "acme/widget"
KEY = "gh:acme/widget#199"
HEAD, BASE = "head1", "base1"
PR = PRRef(repo=REPO, number=3, url=f"https://github.com/{REPO}/pull/3", head_sha=HEAD)
TOKEN = "ghs_classify_secret_42"  # noqa: S105 - fake
PROJECT_FILE = """name: acme
fact: ">=0.36"
repositories:
  - full_name: acme/widget
    role: app
"""
GLOBS = {
    "schema_paths": ["core/migrations/**"],
    "api_paths": ["api/openapi.json"],
    "always_review_paths": [".fact/**", ".github/**"],
    "review_before_merge_paths": [".railway/**"],
}
SNAPSHOT = {"openapi": "3.1.0", "paths": {"/runs": {"get": {"summary": "List runs"}}}}


@dataclass
class FakeGitHub:
    """The PR's files as GitHub lists them, and the content of each file at a commit (`{(rev, path): text}`)."""

    files: list[dict] = field(default_factory=list)
    content: dict[tuple[str, str], str] = field(
        default_factory=lambda: {(BASE, "api/openapi.json"): json.dumps(SNAPSHOT)}
    )

    async def handle(self, request: httpx.Request) -> httpx.Response:  # noqa: PLR0911 - one answer per route
        path = request.url.path
        if path == f"/repos/{REPO}/installation":
            return httpx.Response(200, json={"id": 7, "account": {"login": "acme"}})
        if path.endswith("/access_tokens"):
            return httpx.Response(201, json={"token": TOKEN, "expires_at": "2099-01-01T00:00:00Z"})
        if path == f"/repos/{REPO}/pulls/3/files":
            return httpx.Response(200, json=self.files if request.url.params.get("page", "1") == "1" else [])
        if path == f"/repos/{REPO}/pulls/3":
            return httpx.Response(200, json={"base": {"ref": "main"}, "head": {"sha": HEAD}})
        if path == f"/repos/{REPO}/compare/main...{HEAD}":
            return httpx.Response(200, json={"merge_base_commit": {"sha": BASE}})
        rel = path.removeprefix(f"/repos/{REPO}/contents/")
        text = self.content.get((request.url.params.get("ref", ""), rel))
        if text is None:
            return httpx.Response(404, json={"message": "Not Found"})
        return httpx.Response(200, text=text)

    def change(self, files: dict[str, str], status: str = "modified") -> None:
        for rel, text in files.items():
            self.files.append({"filename": rel, "status": status})
            self.content[HEAD, rel] = text


@pytest.fixture(scope="module")
def private_key() -> str:
    return make_key()


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Make the project's registered checkout: its config, naming no task source (the task is never closed)."""
    root = tmp_path / "project"
    (root / ".fact").mkdir(parents=True)
    (root / ".fact" / "project.yaml").write_text(PROJECT_FILE, encoding="utf-8")
    return root


def _snapshot(paths: dict) -> str:
    return json.dumps({**SNAPSHOT, "paths": paths})


async def _classify(
    project: Path, fake: FakeGitHub, key: str, globs: dict[str, list[str]] = GLOBS
) -> list[ClassifySignal]:
    settings = Settings()
    registry = StaticRegistry([ProjectRef(name="acme", home=REPO, path=project)])
    github = GitHubApp(1, key, api_url="https://gh.test", transport=httpx.MockTransport(fake.handle))
    spec = ClassifySignalsInput(run_id="r1", project="acme", task_key=KEY, prs=[PR], **globs)
    return await ClassifyActivities(github, settings, registry).classify_signals(spec)


def _named(signals: list[ClassifySignal]) -> dict[str, list[str]]:
    return {s.name: [p.path for p in s.paths] for s in signals}


async def test_a_change_raising_nothing(project: Path, private_key: str) -> None:
    fake = FakeGitHub()
    fake.change({"src/app.py": "print('hello')\n", "docs/x.md": "doc\n"})
    assert await _classify(project, fake, private_key) == []


async def test_the_paths_are_githubs_list_of_the_prs_files(project: Path, private_key: str) -> None:
    fake = FakeGitHub()
    fake.change({"core/migrations/versions/0042_add.py": "# migration\n"})
    fake.files.append({"filename": "docs/ci.md", "status": "renamed", "previous_filename": ".github/workflows/ci.yaml"})
    signals = await _classify(project, fake, private_key)
    assert signals == [
        ClassifySignal(
            name="schema_change", paths=[ChangedPath(repo=REPO, path="core/migrations/versions/0042_add.py")]
        ),
        ClassifySignal(name="always_review", paths=[ChangedPath(repo=REPO, path=".github/workflows/ci.yaml")]),
    ]


async def test_a_review_before_merge_path_raises_its_own_signal(project: Path, private_key: str) -> None:
    fake = FakeGitHub()
    fake.change({".railway/railway.py": "# the project\n", ".fact/project.yaml": "name: acme\n"})
    assert _named(await _classify(project, fake, private_key)) == {
        "always_review": [".fact/project.yaml"],
        "review_before_merge": [".railway/railway.py"],
    }


async def test_an_added_route_is_an_api_change_only(project: Path, private_key: str) -> None:
    fake = FakeGitHub()
    fake.change({"api/openapi.json": _snapshot({**SNAPSHOT["paths"], "/tasks": {"get": {"summary": "List tasks"}}})})
    assert _named(await _classify(project, fake, private_key)) == {"api_change": ["api/openapi.json"]}


async def test_a_removed_or_changed_route_is_api_breaking(project: Path, private_key: str) -> None:
    for paths in ({"/tasks": {"get": {"summary": "List tasks"}}}, {"/runs": {"get": {"summary": "All runs"}}}):
        fake = FakeGitHub()
        fake.change({"api/openapi.json": _snapshot(paths)})
        named = _named(await _classify(project, fake, private_key))
        assert named == {"api_change": ["api/openapi.json"], "api_breaking": ["api/openapi.json"]}


async def test_the_globs_are_the_inputs_alone(project: Path, private_key: str) -> None:
    fake = FakeGitHub()
    fake.change({".github/workflows/ci.yaml": "on: push\n", "core/migrations/0042_add.py": "# migration\n"})
    assert await _classify(project, fake, private_key, globs={}) == []


class _ClosedSource:
    async def is_closed(self, key: str) -> bool:
        return key == KEY


async def test_a_closed_task(project: Path, private_key: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(classify, "source_for", lambda *_args, **_kw: _ClosedSource())
    fake = FakeGitHub()
    fake.change({"src/app.py": "print('x')\n"})
    assert await _classify(project, fake, private_key) == [ClassifySignal(name="task_closed")]


async def test_an_unregistered_project_fails_for_good(private_key: str) -> None:
    spec = ClassifySignalsInput(run_id="r1", project="acme", task_key=KEY, prs=[PR])
    settings = Settings()
    github = GitHubApp(1, private_key, api_url="https://gh.test", transport=httpx.MockTransport(FakeGitHub().handle))
    with pytest.raises(ApplicationError) as exc:
        await ClassifyActivities(github, settings).classify_signals(spec)
    assert exc.value.non_retryable


def test_matches() -> None:
    assert matches(".fact/workflows/standard.py", [".fact/**"])
    assert matches("core/migrations/versions/1.py", ["core/migrations/**"])
    assert not matches("core/migrations.py", ["core/migrations/**"])
    assert not matches("api/v2/openapi.json", ["api/openapi.json"])


def test_removes_or_changes() -> None:
    old = {"a": [1, 2], "b": {"c": "x"}}
    assert not removes_or_changes(old, {"a": [2, 1, 3], "b": {"c": "x", "d": 1}, "e": 0})
    assert removes_or_changes(old, {"a": [1], "b": {"c": "x"}})
    assert removes_or_changes(old, {"a": [1, 2], "b": {"c": "y"}})
    assert removes_or_changes(old, {"a": [1, 2]})
    assert removes_or_changes(old, None)
