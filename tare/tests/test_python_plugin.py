from pathlib import Path

import pytest
from repos import commit, init
from sample import SAMPLE

from tare.detect import detect
from tare.plugins import active, python
from tare.plugins.python import PythonPlugin, ruff_cap


def test_python_metrics(tmp_path: Path) -> None:
    root = init(tmp_path / "repo")
    commit(root, "2026-01-01T10:00:00", SAMPLE)
    layout = detect(root)

    found = PythonPlugin().collect(layout)

    assert [plugin.name for plugin in active(layout)] == ["python", "typescript"]
    assert found["files"] == 3  # the generated module and the migration are left out
    # the suppression written inside a string is no comment
    assert found["suppressions"] == {"noqa": 1, "type_ignore": 1}
    # grade: two branches, complexity 3, at the repository's cap of 3
    assert found["complexity_cap"] == {"cap": 3, "source": "pyproject.toml", "functions": 4, "at_cap": 1, "over_cap": 0}
    # over the app alone: what only tests call is dead too
    assert found["dead_code"]["by_type"] == {"function": 3}  # grade, size, never_called
    cognitive = found["cognitive_complexity"]
    assert cognitive["functions"] == 4
    assert cognitive["max"] == 2


def test_the_cap_is_ruffs_default_without_a_config(tmp_path: Path) -> None:
    assert ruff_cap(tmp_path) == (10, "ruff's default")
    (tmp_path / "ruff.toml").write_text("[mccabe]\nmax-complexity = 12\n", encoding="utf-8")
    assert ruff_cap(tmp_path) == (12, "ruff.toml")


TYPED = """\
from typing import Any, cast
import typing

import notinstalled_pkg


class Store:
    def get(self, key: str) -> Any:
        return cast("Any", key)

    def put(self, key, value: typing.Any) -> None:
        pass


def loose(items):
    return typing.cast(list, items)


async def fetch(url: str, *args: int, **kwargs: str) -> str:
    return url
"""


def test_type_looseness_and_dependencies(tmp_path: Path) -> None:
    root = init(tmp_path / "repo")
    files = {
        "pyproject.toml": '[project]\nname = "typed"\nversion = "1"\ndependencies = ["unused-pkg"]\n',
        "typed/__init__.py": "",
        "typed/store.py": TYPED,
        "tools/pyproject.toml": '[project]\nname = "tools"\nversion = "1"\ndependencies = []\n',
        "tools/run.py": "import yaml_free_pkg\n",
    }
    commit(root, "2026-01-01T10:00:00", files)

    found = PythonPlugin().collect(detect(root))

    # get and fetch are complete; put misses `key`, loose everything; `cast("Any", ...)` names it in a string
    assert found["type_looseness"] == {"functions": 4, "annotated": 2, "annotated_share": 0.5, "any": 2, "casts": 2}
    projects = found["dependencies"]["projects"]
    assert projects["."]["missing"] == ["notinstalled_pkg"]  # tools/ is its own project, left to its own run
    assert projects["."]["unused"] == ["unused-pkg"]
    assert projects["tools"]["missing"] == ["yaml_free_pkg"]


def test_a_dependency_check_that_cannot_run_is_recorded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = init(tmp_path / "repo")
    commit(root, "2026-01-01T10:00:00", {"pyproject.toml": "[project]\nname = 'x'\n", "x.py": "X = 1\n"})
    monkeypatch.setattr(python, "DEPTRY_MODULE", "tare_no_such_module")

    found = PythonPlugin().collect(detect(root))

    assert "error" in found["dependencies"]["projects"]["."]
    assert found["type_looseness"]["functions"] == 0
