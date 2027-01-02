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
SINCE = "origin/main"
MARKDOWN = [f"uv run python scripts/markdown_lengths.py --fix --changed-since {SINCE}"]
LENGTHS = ["uv run python scripts/file_lengths.py"]
LINT = [
    "uv run ruff check --fix .",
    "uv run ruff format .",
    "uv run ty check",
    "uv run lint-imports --no-cache pyproject.toml importlinter-cycles.toml",
    "uv run python scripts/docs_inert.py",
    "uv run python scripts/release_downloads.py",
    "uv run python scripts/process_liveness.py",
]
FACT_CHECK = [
    "uv run python -m fact.sdk.check .fact",
    "uv run python -m fact.sdk.check builtin/.fact",
]
AGENT_DOCS = ["uv run python scripts/agent_docs.py --check"]
WEB_TYPES = ["(in web/) pnpm typecheck"]
WEB_LINT = ["(in web/) pnpm lint:fix", "(in web/) pnpm format", *WEB_TYPES]
ESLINT = "(in web/) pnpm exec eslint --fix --no-warn-ignored"
PRETTIER = "(in web/) pnpm exec prettier --write --ignore-unknown"


def planned(paths: list[str], *modes: str, **kwargs: object) -> list[str]:
    return [
        str(command).removeprefix("$ ") for command in check.plan(paths, modes or check.MODES, since=SINCE, **kwargs)
    ]


def pytest_run(paths: list[str], **kwargs: object) -> list[str]:
    return [command for command in planned(paths, "test", **kwargs) if "pytest" in command]


@pytest.mark.parametrize(
    ("paths", "commands"),
    [
        (["docs/spec/07-reference-workflow.md", "CLAUDE.md"], MARKDOWN),
        (["README.md", "worker/README.md", "site/README.md"], MARKDOWN),
        (["docs/gone.md"], []),
        (["docs/spec/mockups/home/index.html"], []),
        ([], []),
    ],
)
def test_only_docs_fixes_the_changed_markdown_alone(paths: list[str], commands: list[str]) -> None:
    assert planned(paths, exists=lambda path: "gone" not in path) == commands


def test_a_changed_agents_md_runs_its_size_check_too_even_with_only_docs() -> None:
    # the size last, on the fixed file
    assert planned(["AGENTS.md", "docs/spec/README.md"]) == [*MARKDOWN, "uv run python scripts/agents_size.py"]
    assert planned(["AGENTS.md"], "test") == []


@pytest.mark.parametrize(
    ("paths", "changed"),
    [
        (["worker/src/fact/worker/slots.py", "pyproject.toml", ".fact/project.yaml"], []),
        (["cli/tests/test_dev.py", "cli/tests/conftest.py", "cli/src/fact/cli/dev.py"], ["cli/tests/test_dev.py"]),
        (["testing/test_shard.py", "worker/tests/test_a.py"], ["testing/test_shard.py", "worker/tests/test_a.py"]),
    ],
)
def test_a_python_change_runs_its_test_files_and_the_whole_codebase_s(paths: list[str], changed: list[str]) -> None:
    assert pytest_run(paths) == [" ".join(["uv run pytest", *changed, *check.WHOLE_CODEBASE_TESTS])]


def test_a_changed_test_of_the_whole_codebase_runs_once() -> None:
    (command,) = pytest_run(["core/tests/test_models.py"])
    assert command.count("core/tests/test_models.py") == 1


def test_the_whole_codebase_s_tests_exist() -> None:
    assert [path for path in check.WHOLE_CODEBASE_TESTS if not (check.ROOT / path).is_file()] == []


def test_a_deleted_test_file_is_not_run() -> None:
    (command,) = pytest_run(["worker/tests/test_gone.py"], exists=lambda _: False)
    assert "test_gone.py" not in command


@pytest.mark.parametrize(
    ("paths", "lint"),
    [
        (["worker/src/fact/worker/slots.py"], LINT + LENGTHS),
        (["sdk/src/fact/sdk/checks.py"], LINT + FACT_CHECK + AGENT_DOCS + LENGTHS),
        ([".fact/prompts/implement.md"], MARKDOWN + LINT + FACT_CHECK + LENGTHS),
        (["builtin/.fact/workflows/results.py"], LINT + FACT_CHECK + LENGTHS),
        # the lengths last: the fixers change them
        (
            ["web/design/tokens.json", "web/src/app.tsx", "web/src/gone.ts"],
            [f"{ESLINT} src/app.tsx", f"{PRETTIER} design/tokens.json src/app.tsx", *WEB_TYPES, *LENGTHS],
        ),
        (["web/src/gone.ts"], WEB_TYPES + LENGTHS),
        (["web/eslint.config.js", "web/src/app.tsx"], WEB_LINT + LENGTHS),
        (["api/openapi.json"], LINT + AGENT_DOCS + WEB_TYPES + LENGTHS),
        (["core/src/fact/core/rootless_docker/account.txt"], LINT + AGENT_DOCS + WEB_TYPES + LENGTHS),
        (["site/src/pages/index.astro"], LENGTHS),
    ],
)
def test_lint_runs_the_python_checks_and_the_web_ones_by_path(paths: list[str], lint: list[str]) -> None:
    assert planned(paths, "lint", exists=lambda path: "gone" not in path) == lint


def test_the_files_that_lint_the_whole_ui_exist() -> None:
    assert [path for path in check.WEB_LINT_CONFIG if not (check.ROOT / path).is_file()] == []


@pytest.mark.parametrize(
    ("paths", "command"),
    [
        (["web/src/a.tsx", "web/src/b.ts"], "pnpm exec vitest related --run src/a.tsx src/b.ts"),
        (["web/src/a.tsx", "web/design/tokens.json"], "pnpm test"),  # tests read the design without importing it
        (["web/src/a.tsx", "web/src/gone.ts"], "pnpm test"),
    ],
)
def test_a_web_change_runs_the_tests_that_import_it_and_no_pytest(paths: list[str], command: str) -> None:
    assert planned(paths, "test", exists=lambda path: "gone" not in path) == [f"(in web/) {command}"]


def test_paths_with_backslashes_are_read_as_posix() -> None:
    (command,) = pytest_run(["worker\\tests\\test_a.py"])
    assert "worker/tests/test_a.py" in command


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


@pytest.mark.parametrize("mask", ["web/public/brand/pencil/cups-line.webp", "site/src/assets/pencil/cups-line.webp"])
def test_a_changed_pencil_mask_is_checked_against_its_source(mask: str) -> None:
    assert "uv run python scripts/pencil_masks.py --check" in planned([mask], "lint")
