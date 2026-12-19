"""A project's workflows with those of the base it extends, read by the API alone: no runner is connected here."""

# ruff: noqa: F811 - the fixture imported from settings_env by name
import pytest
from fact.api.task_ref import TaskReadError, project_files
from fact.core.settings import REPO_ROOT, Settings
from fact.core.settings_sections import ProjectRef
from httpx import AsyncClient

from .settings_env import HOME, PROJECT_YAML, STANDARD_PY, FakeGitHub, github  # noqa: F401 - a fixture

BASE = "Kahncode/shared"
EXTENDS_BASE = f"{PROJECT_YAML}extends:\n  repo: {BASE}\n  ref: v2\n  path: fact\n"
FIVE_FIXES = "stages:\n  checks: {max_fixes: 5}\n"
URL = "/api/v1/projects/remote/workflows"


@pytest.fixture
def stock(github: FakeGitHub) -> FakeGitHub:
    """`remote` as onboarding leaves a project: `extends: stock`, no workflow file of its own."""
    github.files = {".fact/project.yaml": f"{PROJECT_YAML}extends: stock\n"}
    return github


@pytest.fixture
def shared(github: FakeGitHub) -> FakeGitHub:
    """`remote` on the workflows of another repository of its account, with none of its own."""
    github.files = {".fact/project.yaml": EXTENDS_BASE}
    github.installed.add(BASE)
    github.bases[BASE] = {"fact/workflows/standard.yaml": FIVE_FIXES, "fact/workflows/standard.py": STANDARD_PY}
    return github


@pytest.mark.usefixtures("stock")
async def test_a_project_on_the_stock_lists_facts_own_workflows(client: AsyncClient) -> None:
    answer = (await client.get(URL)).json()

    assert answer["error"] is None
    files = {p.name for p in (REPO_ROOT / ".fact" / "workflows").glob("*.yaml")}
    assert {w["path"].rsplit("/", 1)[1] for w in answer["workflows"]} >= files
    assert {w["base"]["name"] for w in answer["workflows"]} == {"stock"}


async def test_a_projects_own_file_replaces_the_stocks_of_that_name(client: AsyncClient, stock: FakeGitHub) -> None:
    stock.files[".fact/workflows/standard.yaml"] = FIVE_FIXES

    workflows = {w["name"]: w for w in (await client.get(URL)).json()["workflows"]}

    assert workflows["standard"]["base"] is None
    assert workflows["standard"]["stages"] == [{"stage": "checks", "prompt": None, "max_fixes": 5}]
    assert workflows["plan"]["base"]["name"] == "stock"


async def test_a_repository_base_is_read_at_its_ref_with_a_token_for_it_alone(
    client: AsyncClient, shared: FakeGitHub
) -> None:
    workflows = {w["name"]: w for w in (await client.get(URL)).json()["workflows"]}

    assert workflows["standard"]["path"] == "fact/workflows/standard.yaml"
    assert workflows["standard"]["base"] == {"name": BASE, "repo": BASE, "ref": "v2"}
    assert workflows["standard"]["stages"] == [{"stage": "checks", "prompt": None, "max_fixes": 5}]
    assert workflows["hotfix"]["path"] == "fact/workflows/standard.py"
    assert shared.minted == [BASE]


async def test_a_base_of_another_account_gets_no_token_of_that_account(client: AsyncClient, shared: FakeGitHub) -> None:
    shared.accounts[BASE] = 99

    assert (await client.get(URL)).json()["error"] is None  # public: the home's own token reads it
    assert shared.minted == []


async def test_a_base_fact_cannot_read_is_said(client: AsyncClient, shared: FakeGitHub) -> None:
    shared.bases.clear()

    answer = (await client.get(URL)).json()

    assert answer["workflows"] == []
    assert f"the base {BASE} has no fact/ folder at v2" in answer["error"]


async def test_a_run_starts_with_the_stage_settings_of_its_base(shared: FakeGitHub, settings: Settings) -> None:
    ref = ProjectRef(name="remote", home=HOME)

    _, workflows = await project_files(settings, ref)
    assert workflows["standard"].stages["checks"].max_fixes == 5  # noqa: PLR2004

    shared.bases[BASE]["fact/workflows/standard.yaml"] = "stages: {checks: {max_fixes: many}}\n"
    with pytest.raises(TaskReadError, match=f"base {BASE}:fact/workflows/standard.yaml"):
        await project_files(settings, ref)
