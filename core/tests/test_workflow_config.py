"""Workflow config files: loading `.fact/workflows/<name>.yaml` and picking a task's workflow by them."""

from pathlib import Path

import pytest
from fact.core.project_config import ConfigError
from fact.core.workflow_config import Serves, WorkflowConfig, load_workflow_configs, select_workflow

CONFIGS = {
    "standard": WorkflowConfig(),  # no `serves`: only ever the default
    "quick": WorkflowConfig(serves=Serves(complexities=["trivial"])),
    "bugfix": WorkflowConfig(serves=Serves(types=["bug"])),
    "deep_bugfix": WorkflowConfig(serves=Serves(types=["bug"], complexities=["complex"])),
}


@pytest.mark.parametrize(
    ("task_type", "complexity", "expected"),
    [
        ("feature", "standard", "standard"),  # nothing serves it: the project default
        ("feature", "trivial", "quick"),
        ("bug", "trivial", "bugfix"),  # the type alone beats the complexity alone
        ("bug", "complex", "deep_bugfix"),  # type and complexity beat the type alone
    ],
)
def test_a_task_gets_the_workflow_serving_it_most_closely(task_type: str, complexity: str, expected: str) -> None:
    assert select_workflow(CONFIGS, "standard", task_type, complexity) == expected


def test_a_tie_goes_to_the_first_name() -> None:
    both = {"b": WorkflowConfig(serves=Serves(types=["bug"])), "a": WorkflowConfig(serves=Serves(types=["bug"]))}
    assert select_workflow(both, "standard", "bug", "standard") == "a"


def _write(home: Path, name: str, text: str) -> None:
    folder = home / ".fact" / "workflows"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8")


def test_files_load_by_workflow_name(tmp_path: Path) -> None:
    _write(tmp_path, "standard.yaml", "serves: {types: [bug]}\nstages:\n  checks: {max_fixes: 1}\n")
    _write(tmp_path, "_draft.yaml", "not: valid")
    configs = load_workflow_configs(tmp_path)
    assert list(configs) == ["standard"]
    assert configs["standard"].stages["checks"].max_fixes == 1


@pytest.mark.parametrize(
    ("text", "field"),
    [
        ("stages:\n  '*': {prompt: implement}\n", "stages"),
        ("stages:\n  Not-A-Stage: {prompt: implement}\n", "stages"),
        ("stages:\n  review: {model: opus}\n", "model"),  # a harness and model are the code's
        ("stages:\n  review: {harness: claude-code}\n", "harness"),
        ("serves: {types: [epic]}\n", "serves.types"),
        ("stages:\n  review: {modle: opus}\n", "modle"),
    ],
)
def test_a_bad_file_is_refused_naming_it_and_the_field(tmp_path: Path, text: str, field: str) -> None:
    _write(tmp_path, "standard.yaml", text)
    with pytest.raises(ConfigError, match=r"standard\.yaml") as exc:
        load_workflow_configs(tmp_path)
    assert field in str(exc.value)
