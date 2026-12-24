"""A refused version is classified by where its fix is made, where each failure is raised (`load_errors.py`)."""

from pathlib import Path

import pytest
from fact.core.refusals import RefusalClass
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.core.version import VERSION
from fact.worker.generation import Refused, load_projects
from fact.worker.load_errors import git_error
from fact.worker.loader import load_checkout
from fact.worker.runners import LocalRunner
from fact.worker.secrets import declared_harnesses, lacking
from home_repo import HELLO, HOME, HomeRepo, _project, with_route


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
    assert "ZAI_KEY_FOR_THIS_TEST" in lacking(
        declared_harnesses(version.workflows), "acme/local"
    )  # its heartbeat says it lacks it


CHOICES_WORKFLOW = """
from fact.sdk import Interactive, Workflow, claude_code, codex, workflow


@workflow("talk")
class Talk(Workflow):
    talk = Interactive("Talk", choices={"Opus": claude_code(model="opus"), "GPT": codex()})

    async def steps(self) -> None:
        await self.talk()
"""


async def test_a_chat_choice_whose_secret_the_runner_lacks_is_reported(settings: Settings, tmp_path: Path) -> None:
    checkout = tmp_path / "home é"
    project = "name: x\nfact: '~" + VERSION + "'\nrepositories: [{full_name: " + HOME + ", role: app}]\n"
    files = {".fact/project.yaml": project, ".fact/workflows/talk.py": CHOICES_WORKFLOW, ".fact/prompts/talk.md": "x"}
    for name, text in with_route(files).items():
        (checkout / name).parent.mkdir(parents=True, exist_ok=True)
        (checkout / name).write_text(text, encoding="utf-8")
    shas = ("c" * 40, "b" * 40, "f" * 40)

    held = {"CLAUDE_CODE_OAUTH_TOKEN": "x"}
    version = await load_checkout(_project(), HOME, checkout, shas, settings, build_sandboxes=False, secrets=held)

    assert version.choices_missing == ("CODEX_API_KEY",)
