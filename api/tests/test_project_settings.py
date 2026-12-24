"""The Settings tab's routes: workflow files read from GitHub, the GitHub access check and the label sync."""

# ruff: noqa: F811 - fixtures imported from settings_env by name
from http import HTTPStatus

import pytest
from fact.api.config_lines import section_lines
from fact.api.schemas import LineRange
from fact.core.github import FACT_LABELS
from httpx import AsyncClient
from settings_env import HOME, PROJECT_YAML, FakeGitHub, github  # noqa: F401 - fixtures


@pytest.mark.usefixtures("github")
async def test_workflow_files_are_read_from_the_home_on_github(client: AsyncClient) -> None:
    answer = await client.get("/api/v1/projects/remote/workflows")

    assert answer.status_code == HTTPStatus.OK, answer.text
    assert answer.json() == {
        "error": None,
        "secrets": ["CLAUDE_CODE_OAUTH_TOKEN"],  # its code names no harness: Claude Code's
        "workflows": [
            {
                "name": "standard",
                "path": ".fact/workflows/standard.yaml",
                "base": None,
                "stages": [
                    {"stage": "checks", "prompt": "fix_checks", "max_fixes": 3},
                ],
                "change_sets": [  # from the code's declaration
                    {
                        "step": "ship",
                        "merge_method": "rebase",
                        "auto_merge": False,
                    }
                ],
                "lines": {"start": 1, "end": 4},  # the whole file, for its link on GitHub
            },
            {
                "name": "hotfix",
                "path": ".fact/workflows/standard.py",  # its code: it has no file of settings
                "base": None,
                "stages": [],
                "change_sets": [
                    {
                        "step": "ship",
                        "merge_method": "rebase",
                        "auto_merge": False,
                    }
                ],
                "lines": None,
            },
        ],
    }


async def test_workflows_read_from_github_are_reused_within_the_cache_window(
    client: AsyncClient, github: FakeGitHub
) -> None:
    first = await client.get("/api/v1/projects/remote/workflows")
    read = len(github.paths)
    github.files[".fact/workflows/standard.yaml"] = "not: [valid"  # changed on GitHub since: not read again yet

    second = await client.get("/api/v1/projects/remote/workflows")

    assert read > 0
    assert len(github.paths) == read
    assert second.json() == first.json()


async def test_an_invalid_workflow_file_is_said_not_raised(client: AsyncClient, github: FakeGitHub) -> None:
    github.files[".fact/workflows/standard.yaml"] = "stages: {checks: {max_fixes: many}}\n"

    answer = (await client.get("/api/v1/projects/remote/workflows")).json()

    assert answer["workflows"] == []
    assert "standard.yaml" in answer["error"]


async def test_the_access_check_reports_each_repository_never_the_token(
    client: AsyncClient, github: FakeGitHub
) -> None:
    github.installed = set()

    denied = await client.post("/api/v1/projects/remote/github/check")
    github.installed = {HOME}
    allowed = await client.post("/api/v1/projects/remote/github/check")

    assert denied.json()["repositories"] == [
        {
            "full_name": HOME,
            "ok": False,
            "installation_id": None,
            "account": None,
            "expires_at": None,
            "error": f"the App is not installed on {HOME}",
        }
    ]
    assert allowed.json() == {
        "app_slug": "fact-factory",
        "app_id": 12,
        "error": None,
        "repositories": [
            {
                "full_name": HOME,
                "ok": True,
                "installation_id": 34,
                "account": "Kahncode",
                "expires_at": "2026-11-29T13:00:00Z",
                "error": None,
            }
        ],
        "runner": None,  # not on a `github` pool
    }
    assert "ghs_secret" not in allowed.text


@pytest.mark.parametrize(
    ("permissions", "files", "problems"),
    [
        ({"actions": "write"}, [".github/workflows/fact-runner.yaml"], []),
        (
            {"actions": "read"},
            [],
            [
                f"the GitHub App lacks the actions: write permission on {HOME}, needed to dispatch runs",
                f"the runner workflow .github/workflows/fact-runner.yaml is not on {HOME}'s default branch main",
            ],
        ),
    ],
)
async def test_the_access_check_names_what_a_github_pool_lacks_to_dispatch(
    client: AsyncClient,
    github: FakeGitHub,
    permissions: dict[str, str],
    files: list[str],
    problems: list[str],
) -> None:
    github.files[".fact/project.yaml"] = (
        PROJECT_YAML.replace("pools: [{name: local}]\n", "") + "pools: [{name: actions, type: github}]\n"
    )
    github.files |= dict.fromkeys(files, "on: workflow_dispatch\n")
    github.permissions = permissions

    runner = (await client.post("/api/v1/projects/remote/github/check")).json()["runner"]

    assert runner["problems"] == problems
    assert (runner["actions_write"], runner["workflow_found"]) == (not problems, not problems)
    assert (runner["pool"], runner["repository"], runner["branch"]) == ("remote/actions", HOME, "main")


async def test_labels_are_synced_on_the_task_repository(client: AsyncClient, github: FakeGitHub) -> None:
    answer = await client.post("/api/v1/projects/remote/labels/sync")

    assert answer.status_code == HTTPStatus.OK, answer.text
    assert answer.json()["repo"] == HOME
    assert answer.json()["changed"] == len(FACT_LABELS) == len(github.created)


async def test_a_project_without_a_task_source_has_no_labels_to_sync(client: AsyncClient, github: FakeGitHub) -> None:
    github.files[".fact/project.yaml"] = PROJECT_YAML.replace(f"task_source:\n  type: github\n  repo: {HOME}\n", "")

    answer = await client.post("/api/v1/projects/remote/labels/sync")

    assert answer.status_code == HTTPStatus.CONFLICT
    assert "names no task source" in answer.json()["detail"]


@pytest.mark.usefixtures("github")
async def test_each_setting_written_in_project_yaml_has_its_lines(client: AsyncClient) -> None:
    lines = (await client.get("/api/v1/projects/remote")).json()["settings_lines"]

    assert lines["repositories"] == {"start": 3, "end": 5}
    assert lines["workflows"] == {"start": 9, "end": 10}
    assert "experiments" not in lines  # left at its default: not written in the file


def test_a_section_ends_before_trailing_blank_and_comment_lines() -> None:
    text = "name: x\n\nplanning:\n  direct_paths: []\n\n# the budget\nbudget_usd_per_day: 5\n"

    assert section_lines(text) == {
        "name": LineRange(start=1, end=1),
        "planning": LineRange(start=3, end=4),
        "budget_usd_per_day": LineRange(start=7, end=7),
    }
