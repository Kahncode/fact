"""`fact.sdk.check` on an external `Script`: it must say how it runs in a dry run (`dry`)."""

from pathlib import Path

import pytest
from check_project import WORKFLOW, write_project
from fact.sdk import check

MODELS = """
from pydantic import BaseModel


class DeployOut(BaseModel):
    url: str

"""


def _with_script(arguments: str) -> str:
    return WORKFLOW.replace(
        "from fact.sdk import Agent, Checks, Workflow, workflow",
        "from fact.sdk import Agent, Checks, Script, Workflow, workflow\n" + MODELS,
    ).replace(
        '    implement = Agent("Implement")\n',
        f'    implement = Agent("Implement")\n    deploy = Script("Deploy", run=["deploy"], {arguments})\n',
    )


def _messages(fact_dir: Path) -> str:
    return "\n".join(str(p) for p in check.check(fact_dir))


def test_an_external_script_without_dry_fails(tmp_path: Path) -> None:
    fact_dir = write_project(tmp_path, _with_script("output=DeployOut, external=True"))

    assert "deploy: `external=True` needs `dry`" in _messages(fact_dir)


def test_a_dry_output_that_does_not_match_the_output_model_fails(tmp_path: Path) -> None:
    fact_dir = write_project(tmp_path, _with_script("output=DeployOut, external=True, dry={'link': 'x'}"))

    assert "deploy: its `dry` output does not match its `output` model" in _messages(fact_dir)


@pytest.mark.parametrize(
    "arguments",
    [
        "output=DeployOut, external=True, dry='self'",
        "output=DeployOut, external=True, dry=DeployOut(url='https://example.com')",
        "output=DeployOut, external=True, dry={'url': 'https://example.com'}",
        "output=DeployOut",
    ],
)
def test_an_external_script_saying_how_it_runs_dry_passes(tmp_path: Path, arguments: str) -> None:
    assert check.check(write_project(tmp_path, _with_script(arguments))) == []
