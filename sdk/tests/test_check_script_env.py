"""`fact.sdk.check` on a `Script`'s `env`: strings and `secret(...)` references, none of the step protocol's names."""

from pathlib import Path

import pytest
from check_project import WORKFLOW, write_project
from fact.sdk import check


@pytest.mark.parametrize(
    ("env", "found"),
    [
        ('{"TOKEN": secret("USAGE_TOKEN"), "REGION": "eu"}', ""),
        ('{"TOKEN": 42}', "`env` TOKEN is a string or `secret(name)`, not int"),
        ('{"FACT_RESULT": "mine.json"}', "`env` cannot set 'FACT_RESULT'"),
    ],
)
def test_a_scripts_env_holds_strings_and_secrets_by_name(tmp_path: Path, env: str, found: str) -> None:
    code = WORKFLOW.replace("import Agent, Checks,", "import Agent, Checks, Script, secret,").replace(
        '    implement = Agent("Implement")\n',
        f'    implement = Agent("Implement")\n    usage = Script("Usage", run=["usage"], env={env})\n',
    )
    messages = "\n".join(str(p) for p in check.check(write_project(tmp_path, code)))

    assert found in messages if found else messages == ""
