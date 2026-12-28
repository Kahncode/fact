"""The task source interface: key parsing, branch names and `source_for`."""

import pytest
from fact.core.github import GitHubApp, GitHubAppConfigError
from fact.core.project_config import ProjectConfig
from fact.core.settings import Settings
from fact.core.tasks import (
    GitHubIssuesSource,
    TaskKey,
    analyze_task_name,
    branch_name,
    dependency_key,
    internal_key,
    is_analyze_task,
    parse_key,
    source_for,
)
from fact.core.types import Task
from fake_github_issues import FakeApp, FakeGitHub, issue


def _config(*, github: bool = True) -> ProjectConfig:
    fields: dict[str, object] = {
        "name": "p",
        "fact": ">=0.36",
        "repositories": [{"full_name": "acme/app", "role": "app"}],
    }
    if github:
        fields["task_source"] = {"type": "github", "repo": "acme/tasks"}
    return ProjectConfig.model_validate(fields)


@pytest.mark.parametrize(
    ("key", "parsed"),
    [
        ("gh:acme/app#12", TaskKey(prefix="gh", id="12", repo="acme/app")),
        ("gh:Kahn-code/my.repo_x#7", TaskKey(prefix="gh", id="7", repo="Kahn-code/my.repo_x")),
        ("fact:acme/nightly-deps", TaskKey(prefix="fact", id="nightly-deps", project="acme")),
    ],
)
def test_parse_key(key: str, parsed: TaskKey) -> None:
    assert parse_key(key) == parsed


def test_an_analysis_task_is_its_projects_own_named_by_its_experiment() -> None:
    key = internal_key("acme", analyze_task_name("web-tone"))

    assert key == "fact:acme/analyze-web-tone"
    assert is_analyze_task(key)


@pytest.mark.parametrize("key", ["fact:acme/analyze-", "fact:acme/analyze-acme.tone", "fact:acme/edit-1"])
def test_a_key_that_names_no_experiment_is_no_analysis_task(key: str) -> None:
    assert not is_analyze_task(key)


def test_github_key_number() -> None:
    assert parse_key("gh:acme/app#12").number == 12  # noqa: PLR2004
    assert parse_key("fact:acme/nightly").number is None


@pytest.mark.parametrize(
    "key",
    [
        "",
        "M1-02",
        "task:M1-02",
        "gh:acme/app#1\n",
        "gh:acme/app",
        "gh:acme#1",
        "gh:acme/app#0",
        "gh:acme/app#x",
        "gh:acme/..#1",
        "gh:acme/.#1",
        "lin:APP-1",
        "fact:acme",
        "fact:acme/",
        "fact:acme/../x",
        "fact:acme/a/b",
    ],
)
def test_parse_key_rejects(key: str) -> None:
    with pytest.raises(ValueError, match="invalid task key"):
        parse_key(key)


def test_branch_name() -> None:
    assert branch_name("gh:acme/app#12") == "fact/gh-12"


def test_a_scheduled_task_gets_a_fresh_branch_per_run_and_a_created_one_shares_one() -> None:
    assert branch_name("fact:acme/Nightly", 3) == "fact/fact-acme-nightly-3"
    assert branch_name("fact:acme/Nightly", 2) != branch_name("fact:acme/Nightly", 3)
    assert branch_name("fact:acme_co/onboard-Widget") == "fact/fact-acme_co-onboard-widget"


def test_dependency_key() -> None:
    issue = Task(key="gh:acme/app#12", id="12", title="t")
    assert dependency_key(issue, "3") == "gh:acme/app#3"
    assert dependency_key(issue, "#3") == "gh:acme/app#3"
    assert dependency_key(issue, "gh:acme/other#4") == "gh:acme/other#4"


def test_source_for_a_project_without_a_task_source_is_none() -> None:
    assert source_for(_config(github=False), Settings()) is None


def test_source_for_github_uses_the_given_app() -> None:
    app = GitHubApp("1", "not-a-key")
    source = source_for(_config(), Settings(), app=app)
    assert isinstance(source, GitHubIssuesSource)
    assert source.repo == "acme/tasks"
    assert source.app is app


def test_source_for_github_needs_a_configured_app() -> None:
    settings = Settings(github_app_id=None, github_app_private_key_path=None)
    with pytest.raises(GitHubAppConfigError):
        source_for(_config(), settings)


async def test_a_run_reads_links_with_its_own_token_alone() -> None:
    github = FakeGitHub()
    github.add(issue(12), repo="acme/tasks")
    app = FakeApp(github)

    source = source_for(_config(), Settings(), app=app, link_repos=["acme/other"])

    assert source is not None
    assert await source.get("gh:acme/tasks#12") is not None
    assert set(app.token_repos) == {"acme/tasks"}
