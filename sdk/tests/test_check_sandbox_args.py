"""The project check reports the workflow `sandbox_args` a runner refuses when it loads the version."""

from pathlib import Path

from check_project import WORKFLOW, write_project
from fact.sdk import check


def test_a_workflow_s_refused_sandbox_args_are_reported_naming_it(tmp_path: Path) -> None:
    args = '    sandbox_args = ("--shm-size", "1g", "--net=host")\n    implement = Agent("Implement")\n'
    fact_dir = write_project(tmp_path, WORKFLOW.replace('    implement = Agent("Implement")\n', args))

    found = [str(p) for p in check.check(fact_dir) if "sandbox_args" in p.message]

    assert len(found) == 1
    assert found[0].startswith("workflow Small: sandbox_args: --net=host")
