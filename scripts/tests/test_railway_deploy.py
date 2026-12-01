"""scripts/railway_deploy.py never deploys a commit older than the one the API runs: pushes deploy in order."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("railway_deploy", SCRIPTS / "railway_deploy.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


railway_deploy = load_script()
COMMIT = "c" * 40
DEPLOYED = "d" * 40


@pytest.mark.parametrize(
    ("deployed", "status", "expected"),
    [
        (DEPLOYED, "ahead", True),  # the push comes after what runs
        (DEPLOYED, "diverged", True),  # `main` was rewritten: the push is what `main` is now
        (DEPLOYED, "behind", False),  # a later push already deployed: never go back
        (COMMIT, "identical", False),  # a re-run of a deployed push
        (None, "behind", True),  # the API cannot say what it runs
    ],
)
def test_deploys_only_after_what_runs(deployed: str | None, status: str, expected: bool) -> None:  # noqa: FBT001
    assert railway_deploy.should_deploy(COMMIT, deployed, lambda _base, _head: status) is expected
