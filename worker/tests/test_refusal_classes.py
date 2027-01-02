"""A refused version is classified by where its fix is made, where each failure is raised (`load_errors.py`)."""

from pathlib import Path

import pytest
from fact.core.refusals import RefusalClass
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.core.version import VERSION
from fact.worker.generation import Refused, load_projects
from fact.worker.load_errors import git_error
from fact.worker.runners import LocalRunner
from home_repo import HELLO, HOME, HomeRepo, _project


@pytest.fixture
def home(tmp_path: Path) -> HomeRepo:
    return HomeRepo(tmp_path)


@pytest.fixture
def runner(settings: Settings, home: HomeRepo) -> LocalRunner:
    return LocalRunner(settings, remote_url=lambda _name: home.bare.as_uri())


@pytest.mark.parametrize(
    ("files", "found"),
    [
        ({"README.md": "no config\n"}, ("no .fact/ folder", None, None)),
        (
            {".fact/project.yaml": "name: x\nfact: [\n", ".fact/workflows/hello.py": HELLO},
            ("cannot read", ".fact/project.yaml", 3),
        ),
    ],
)
async def test_a_home_without_fact_or_with_an_invalid_project_yaml_is_the_projects_and_settled(
    settings: Settings,
    home: HomeRepo,
    runner: LocalRunner,
    files: dict[str, str],
    found: tuple[str, str | None, int | None],
) -> None:
    sha = home.push(files)
    refused: list[Refused] = []

    assert (
        await load_projects(settings, runner, "f" * 40, [ProjectRef(name=_project(), home=HOME)], refused=refused) == []
    )

    (item,) = refused
    assert (item.refusal_class, item.settled, item.home_sha) == (RefusalClass.PROJECT, True, sha)
    assert (found[0] in item.error, item.file, item.line) == (True, found[1], found[2])


@pytest.mark.parametrize(
    ("output", "refusal_class"),
    [
        ("remote: Repository not found. fatal: repository 'https://github.com/o/r/' not found", RefusalClass.ACCESS),
        ("fatal: Authentication failed for 'https://github.com/o/r/'", RefusalClass.ACCESS),
        ("fatal: unable to access 'https://github.com/o/r/': Could not resolve host: github.com", RefusalClass.MACHINE),
        ("git@github.com: Permission denied (publickey). fatal: Could not read from remote", RefusalClass.ACCESS),
        ("fatal: could not create work tree dir 'home': Permission denied", RefusalClass.MACHINE),
    ],
)
def test_a_git_failure_is_access_only_when_github_refuses_the_credential(
    output: str, refusal_class: RefusalClass
) -> None:
    error = git_error(["ls-remote", "url", "HEAD"], Path(), 128, [output])

    assert error.refusal_class == refusal_class


AGENT_WORKFLOW = """
from fact.sdk import Agent, Workflow, claude_code, secret, workflow


@workflow("glm")
class Glm(Workflow):
    harness = claude_code(env={"ANTHROPIC_AUTH_TOKEN": secret("ZAI_KEY_FOR_THIS_TEST")})
    implement = Agent("Implement")

    async def steps(self) -> None:
        await self.implement()
"""


@pytest.mark.usefixtures("runs_local")
async def test_a_runner_lacking_a_harness_secret_serves_the_version(
    settings: Settings, home: HomeRepo, runner: LocalRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ZAI_KEY_FOR_THIS_TEST", raising=False)
    project = "name: x\nfact: '~" + VERSION + "'\nrepositories: [{full_name: " + HOME + ", role: app}]\n"
    files = {".fact/project.yaml": project, ".fact/workflows/glm.py": AGENT_WORKFLOW, ".fact/prompts/implement.md": "x"}
    files |= {f".fact/prompts/{name}.md": "x" for name in ("answer",)}
    sha = home.push(files)
    refused: list[Refused] = []

    refs = [ProjectRef(name=_project(), home=HOME)]
    (version,) = await load_projects(settings, runner, "f" * 40, refs, refused=refused)

    assert (version.home_sha, refused) == (sha, [])
