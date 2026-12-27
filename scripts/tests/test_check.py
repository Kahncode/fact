"""
`scripts/check.py` runs only the checks a change needs, as CI's `paths` job decides; CI alone runs the full suite.

`plan` is tested on paths alone, without running a check; `run_all` with a stand-in runner.
"""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "check.py"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


check = load_script()
LENGTHS = ["uv run python scripts/file_lengths.py"]
LINT = [
    "uv run ruff check --fix .",
    "uv run ruff format .",
    "uv run ty check",
    "uv run lint-imports",
    "uv run python scripts/docs_inert.py",
    "uv run python scripts/release_downloads.py",
    "uv run python scripts/process_liveness.py",
]
FACT_CHECK = [
    "uv run python -m fact.sdk.check .fact",
    "uv run python -m fact.sdk.check builtin/.fact",
]
AGENT_DOCS = ["uv run python scripts/agent_docs.py --check"]
WEB_LINT = ["(in web/) pnpm lint:fix", "(in web/) pnpm format", "(in web/) pnpm typecheck"]
LENGTHS_AND_WEB_LINT = [*WEB_LINT, *LENGTHS]  # the lengths last: the fixers change them


def planned(paths: list[str], *modes: str, **kwargs: object) -> list[str]:
    return [str(command).removeprefix("$ ") for command in check.plan(paths, modes or check.MODES, **kwargs)]


def pytest_run(paths: list[str], **kwargs: object) -> list[str]:
    return [command for command in planned(paths, "test", **kwargs) if "pytest" in command]


@pytest.mark.parametrize(
    "paths",
    [
        ["docs/spec/07-reference-workflow.md", "CLAUDE.md"],
        ["README.md", "worker/README.md", "site/README.md"],
        [],
    ],
)
def test_only_docs_runs_nothing(paths: list[str]) -> None:
    assert planned(paths) == []


def test_a_changed_agents_md_runs_its_size_check_alone_even_with_only_docs() -> None:
    assert planned(["AGENTS.md", "docs/spec/README.md"]) == ["uv run python scripts/agents_size.py"]
    assert planned(["AGENTS.md"], "test") == []


@pytest.mark.parametrize(
    ("paths", "run"),
    [
        (["worker/src/fact/worker/slots.py"], ["uv run pytest worker/tests"]),
        (
            ["core/src/fact/core/settings.py"],
            ["uv run pytest core/tests api/tests worker/tests sdk/tests cli/tests harness/tests"],
        ),
        (["sdk/src/fact/sdk/checks.py"], ["uv run pytest worker/tests sdk/tests"]),
        (["api/openapi.json"], ["uv run pytest api/tests"]),
        (["cli/tests/test_dev.py"], ["uv run pytest cli/tests/test_dev.py"]),
        (["cli/tests/conftest.py"], ["uv run pytest cli/tests"]),
        # a changed test file already covered by its package's folder runs once
        (["api/src/fact/api/app.py", "api/tests/test_auth.py"], ["uv run pytest api/tests"]),
        (
            ["worker/tests/test_a.py", "sdk/tests/test_b.py"],
            ["uv run pytest sdk/tests/test_b.py worker/tests/test_a.py"],
        ),
        (["scripts/site_tokens.py"], ["uv run pytest scripts/tests"]),
        (["scripts/tests/test_site_tokens.py"], ["uv run pytest scripts/tests/test_site_tokens.py"]),
        (["pyproject.toml"], ["uv run pytest"]),
        (["uv.lock"], ["uv run pytest"]),
        (["conftest.py", "worker/src/fact/worker/slots.py"], ["uv run pytest"]),
        # `test_routes` names the API's tests: it runs with any of them
        (["api/tests/test_auth.py"], ["uv run pytest api/tests/test_routes.py api/tests/test_auth.py"]),
        (["web/src/app.tsx", "web/design/tokens.json"], []),
        (["site/src/pages/index.astro"], []),
    ],
)
def test_tests_follow_the_changed_packages_and_their_dependents(paths: list[str], run: list[str]) -> None:
    assert pytest_run(paths) == run


PYPROJECT = '[project]\nname = "fact"\nversion = "0.1.0"\ndependencies = []\n'
LOCK = '[[package]]\nname = "other"\nversion = "0.1.0"\n\n[[package]]\nname = "fact"\nversion = "0.1.0"\n'


@pytest.mark.parametrize(
    ("path", "before", "after", "alone"),
    [
        ("pyproject.toml", PYPROJECT, PYPROJECT.replace("0.1.0", "0.2.0"), True),
        ("pyproject.toml", PYPROJECT, PYPROJECT.replace("0.1.0", "0.2.0").replace("[]", '["x"]'), False),
        ("uv.lock", LOCK, LOCK.replace('"fact"\nversion = "0.1.0"', '"fact"\nversion = "0.2.0"'), True),
        ("uv.lock", LOCK, LOCK.replace("0.1.0", "0.2.0"), False),  # another package moved too
        (".fact/project.yaml", 'name: fact\nfact: ">=0.1"\n', 'name: fact\nfact: ">=0.2"\n', True),
        (".fact/project.yaml", 'name: fact\nfact: ">=0.1"\n', 'name: new\nfact: ">=0.2"\n', False),
        ("conftest.py", "a = 1\n", "a = 2\n", False),
    ],
)
def test_a_version_moved_alone_is_told_from_any_other_change(path: str, before: str, after: str, alone: bool) -> None:  # noqa: FBT001
    assert check.version_only(path, before, after) is alone


def test_a_version_moved_alone_runs_the_tests_that_read_it_beside_the_change_s_own() -> None:
    paths = ["pyproject.toml", "uv.lock", "worker/src/fact/worker/slots.py"]
    version_tests = "core/tests/test_version.py sdk/tests/test_api_snapshot.py sdk/tests/test_check.py"
    assert pytest_run(paths, bumped={"pyproject.toml", "uv.lock"}) == [f"uv run pytest worker/tests {version_tests}"]
    assert pytest_run(paths, bumped={"pyproject.toml"}) == ["uv run pytest"]


def test_a_deleted_test_file_is_not_run() -> None:
    assert pytest_run(["worker/tests/test_gone.py"], exists=lambda _: False) == []


@pytest.mark.parametrize(
    ("paths", "lint"),
    [
        (["worker/src/fact/worker/slots.py"], LINT + LENGTHS),
        (["sdk/src/fact/sdk/checks.py"], LINT + FACT_CHECK + AGENT_DOCS + LENGTHS),
        ([".fact/prompts/implement.md"], LINT + FACT_CHECK + LENGTHS),
        (["builtin/.fact/workflows/edit.py"], LINT + FACT_CHECK + LENGTHS),
        (["web/src/app.tsx"], LENGTHS_AND_WEB_LINT),
        (["web/design/tokens.json"], LENGTHS_AND_WEB_LINT),
        (["api/openapi.json"], LINT + AGENT_DOCS + WEB_LINT + LENGTHS),
        (["core/src/fact/core/rootless_docker/account.txt"], LINT + AGENT_DOCS + WEB_LINT + LENGTHS),
        (["site/src/pages/index.astro"], LENGTHS),
    ],
)
def test_lint_runs_the_python_checks_and_the_web_ones_by_path(paths: list[str], lint: list[str]) -> None:
    assert planned(paths, "lint") == lint


def test_a_web_change_runs_the_web_checks_and_no_pytest() -> None:
    assert planned(["web/src/routes/plan.tsx"]) == [*LENGTHS_AND_WEB_LINT, "(in web/) pnpm test"]


def test_paths_with_backslashes_are_read_as_posix() -> None:
    assert pytest_run(["worker\\src\\fact\\worker\\slots.py"]) == ["uv run pytest worker/tests"]


def test_a_failure_does_not_stop_the_others_and_fails_the_run(capsys: pytest.CaptureFixture[str]) -> None:
    commands = check.plan(["api/openapi.json"])
    ran = []

    def runner(command: object) -> int:
        ran.append(command)
        return 1 if len(ran) == 1 else 0

    assert check.run_all(commands, runner) == 1
    assert ran == commands
    assert "1 of" in capsys.readouterr().err


def test_main_with_only_docs_runs_nothing_and_says_why(capsys: pytest.CaptureFixture[str]) -> None:
    assert check.main(["test", "--paths", "docs/spec/README.md"]) == 0
    assert "only docs" in capsys.readouterr().out
