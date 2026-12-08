import json
from pathlib import Path

import pytest
import yaml
from repos import commit, init, write
from sample import SAMPLE

from tare.cli import main
from tare.config import ConfigError, load, parse
from tare.detect import APP, DOCS, GENERATED, TEST, detect
from tare.paths import collapse


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = init(tmp_path / "repo")
    commit(root, "2026-01-01T10:00:00", SAMPLE)
    return root


def test_detects_the_layout_with_no_config(repo: Path) -> None:
    layout = detect(repo)

    categories = {path: item.category for path, item in layout.files.items()}
    assert categories["app/sample/core.py"] == APP
    assert categories["app/tests/test_core.py"] == TEST
    assert categories["web/src/main.test.ts"] == TEST
    assert categories["guide/intro.md"] == DOCS
    for path in ("uv.lock", "migrations/0001_init.py", "web/src/schema.ts", "app/sample/gen.py"):
        assert categories[path] == GENERATED, path
    found = layout.as_dict()
    assert found["languages"]["Python"]["files"] == 5
    assert "pyproject.toml" in found["languages"]["Python"]["manifests"]
    assert found["languages"]["TypeScript"]["files"] == 3
    assert {name: module["manifests"] for name, module in found["modules"].items()} == {
        ".": ["pyproject.toml"],
        "web": ["web/package.json"],
    }
    assert layout.files["web/src/main.ts"].module == "web"
    assert layout.files["app/sample/core.py"].module == "."
    assert found["tests"] == {"files": 2, "folders": ["app/tests"], "patterns": {"*.test.*": 1}}
    assert found["generated"]["reasons"] == {"gitattributes": 1, "header": 1, "lockfile": 1, "migration": 1}
    assert found["generated"]["paths"] == ["app/sample/gen.py", "migrations/", "uv.lock", "web/src/schema.ts"]


def test_only_tracked_files_count(repo: Path) -> None:
    write(repo, {"scratch.py": "x = 1\n"})

    assert "scratch.py" not in detect(repo).files


def test_a_tree_that_is_no_repository_counts_every_file(tmp_path: Path) -> None:
    write(tmp_path, {"main.py": "x = 1\n", "node_modules/lib/index.js": "x\n"})

    assert list(detect(tmp_path).files) == ["main.py"]


def test_a_one_letter_module_folder_keeps_its_files_beside_a_root_module(tmp_path: Path) -> None:
    write(tmp_path, {"pyproject.toml": "[project]\n", "x/package.json": "{}\n", "x/a.py": "x = 1\n"})

    layout = detect(tmp_path)

    assert layout.files["x/a.py"].module == "x"
    assert set(layout.as_dict()["modules"]) == {".", "x"}


def test_the_config_regroups_modules_and_adds_tests_and_generated_files(repo: Path) -> None:
    config = parse({"modules": {"frontend": ["web/"]}, "tests": ["app/sample/core.py"], "generated": ["guide/"]})

    layout = detect(repo, config)

    assert layout.files["web/src/main.ts"].module == "frontend"
    assert "web" not in layout.modules
    assert layout.modules["frontend"]["manifests"] == ["web/package.json"]
    assert layout.files["app/sample/core.py"].category == TEST
    assert layout.files["guide/intro.md"].category == GENERATED


def test_the_config_is_read_from_tare_yaml(tmp_path: Path) -> None:
    (tmp_path / "tare.yaml").write_text(yaml.safe_dump({"exclude": ["vendor/"]}), encoding="utf-8")

    assert load(tmp_path / "tare.yaml").exclude == ("vendor/",)
    assert load(tmp_path / "absent.yaml") == parse(None)


@pytest.mark.parametrize("raw", [{"excludes": ["x"]}, {"exclude": "vendor/"}, {"modules": ["web/"]}, ["x"]])
def test_a_wrong_config_is_refused(raw: object) -> None:
    with pytest.raises(ConfigError):
        parse(raw)


def test_collapse_lists_a_folder_only_when_all_its_files_are_selected() -> None:
    every = ["a/x.py", "a/y.py", "b/c/z.py", "b/w.py", "top.py"]

    assert collapse(["a/x.py", "a/y.py", "b/c/z.py"], every) == ["a/", "b/c/"]
    assert collapse(["a/x.py", "top.py"], every) == ["a/x.py", "top.py"]


def test_the_detect_command_prints_the_layout(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["detect", str(repo)]) == 0

    assert set(json.loads(capsys.readouterr().out)["modules"]) == {".", "web"}
