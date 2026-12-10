"""Workflow config files: loading `.fact/workflows/<name>.yaml`."""

from pathlib import Path

import pytest
from fact.core.project_config import ConfigError
from fact.core.workflow_config import load_workflow_configs


def _write(home: Path, name: str, text: str) -> None:
    folder = home / ".fact" / "workflows"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8")


def test_files_load_by_workflow_name(tmp_path: Path) -> None:
    _write(tmp_path, "standard.yaml", "stages:\n  checks: {max_fixes: 1}\n")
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
        ("serves: {types: [bug]}\n", "serves"),  # routing is the `route` hook's code
        ("stages:\n  review: {modle: opus}\n", "modle"),
    ],
)
def test_a_bad_file_is_refused_naming_it_and_the_field(tmp_path: Path, text: str, field: str) -> None:
    _write(tmp_path, "standard.yaml", text)
    with pytest.raises(ConfigError, match=r"standard\.yaml") as exc:
        load_workflow_configs(tmp_path)
    assert field in str(exc.value)
