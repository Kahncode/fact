"""The project check reports a sandbox a workflow or `default_sandbox` names that has no `Dockerfile`."""

from pathlib import Path

from check_project import WORKFLOW, write_project
from fact.sdk import check


def test_each_named_sandbox_without_a_dockerfile_is_reported_naming_it(tmp_path: Path) -> None:
    boxed = WORKFLOW.replace(
        '    implement = Agent("Implement")\n', '    sandbox = "box"\n    implement = Agent("Implement")\n'
    )
    fact_dir = write_project(tmp_path, boxed)
    (fact_dir / "sandboxes" / "box").mkdir(parents=True)  # a folder, but no Dockerfile
    with (fact_dir / "project.yaml").open("a", encoding="utf-8") as config:
        config.write("default_sandbox: base\n")

    found = sorted((p.where, p.message) for p in check.check(fact_dir) if "has no .fact/sandboxes/" in p.message)

    assert found == [
        (".fact/project.yaml", "sandbox 'base' has no .fact/sandboxes/base/Dockerfile"),
        ("workflow Small", "sandbox 'box' has no .fact/sandboxes/box/Dockerfile"),
    ]


def test_the_stock_image_and_a_sandbox_with_its_dockerfile_pass(tmp_path: Path) -> None:
    stock = WORKFLOW.replace(
        '    implement = Agent("Implement")\n', '    sandbox = "stock"\n    implement = Agent("Implement")\n'
    )
    fact_dir = write_project(tmp_path, stock)
    (fact_dir / "sandboxes" / "base").mkdir(parents=True)
    (fact_dir / "sandboxes" / "base" / "Dockerfile").write_text("ARG FACT_STOCK_IMAGE\nFROM ${FACT_STOCK_IMAGE}\n")
    with (fact_dir / "project.yaml").open("a", encoding="utf-8") as config:
        config.write("default_sandbox: base\n")

    assert [p for p in check.check(fact_dir) if "sandbox" in p.message] == []
