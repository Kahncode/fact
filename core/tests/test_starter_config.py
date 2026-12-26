"""The starter `.fact/` onboarding gives: `project.yaml` extending the stock and `repo.yaml`, valid as they are."""

from pathlib import Path

import yaml
from fact.core.onboarding import OnboardingChoices, ScaffoldInput
from fact.core.starter_config import starter_files
from fact.sdk import check

SPEC = ScaffoldInput(project="widget", home="acme/widget")  # New project's defaults


def test_the_starter_is_project_yaml_extending_the_stock_and_repo_yaml_and_passes_the_check(tmp_path: Path) -> None:
    files = starter_files(SPEC)

    assert sorted(files) == ["project.yaml", "repo.yaml"]  # no workflow, hook or prompt: the stock's
    fact_dir = tmp_path / "widget" / ".fact"
    fact_dir.mkdir(parents=True)
    for name, text in files.items():
        (fact_dir / name).write_text(text, encoding="utf-8")
    assert check.main([str(fact_dir)]) == 0  # laid over fact's own `.fact/`, as `python -m fact.sdk.check .fact`
    config = yaml.safe_load(files["project.yaml"])
    assert config["extends"] == "stock"
    assert [r["full_name"] for r in config["repositories"]] == ["acme/widget"]  # one repository per project
    assert config["task_source"] == {"type": "github", "repo": "acme/widget"}  # the home's issues
    assert config["pools"] == [{"name": "default"}]  # the one Connect a runner joins
    assert config["workflows"] == {"plan": "plan"}
    assert config["planning"] == {"direct_paths": ["docs/**", "*.md"]}
    assert config["classify"] == {}


def test_fact_s_own_tasks_name_no_task_source() -> None:
    choices = OnboardingChoices(task_source="internal")

    files = starter_files(SPEC.model_copy(update={"choices": choices}))

    assert "task_source" not in yaml.safe_load(files["project.yaml"])  # fact's own tasks


def test_stored_choices_new_project_no_longer_asks_are_ignored() -> None:
    stored = {"task_source": "internal", "merging": "merge", "harness": "codex", "runner_pool": "local"}

    choices = OnboardingChoices.stored(stored)  # New project's request is refused them (`extra="forbid"`)

    assert choices.model_dump() == {"task_source": "internal"}
