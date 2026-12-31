"""Every stage of fact's own workflows (`.fact/workflows/`) and of the built-in ones says what it does."""

import importlib
import sys

import pytest
from fact.core.settings import REPO_ROOT
from fact.sdk import Workflow
from standard_env import load_workflow_module

BUILTIN_DIR = REPO_ROOT / "builtin" / ".fact" / "workflows"


def _workflow(folder: str, name: str) -> type[Workflow]:
    if folder == "own":
        module = load_workflow_module(name)
    else:
        if str(BUILTIN_DIR) not in sys.path:
            sys.path.insert(0, str(BUILTIN_DIR))
        module = importlib.import_module(name)
    return getattr(module, name.title().replace("_", ""))


NAMES = [
    (folder, path.stem)
    for folder, where in (("own", REPO_ROOT / ".fact" / "workflows"), ("builtin", BUILTIN_DIR))
    for path in sorted(where.glob("*.py"))
    if not path.name.startswith("_")
]


@pytest.mark.parametrize(("folder", "name"), NAMES)
def test_every_stage_has_a_description(folder: str, name: str) -> None:
    manifest = _workflow(folder, name).manifest()
    assert manifest
    assert [stage["id"] for stage in manifest if not stage["description"]] == []
