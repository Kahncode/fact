from pathlib import Path

from repos import commit, init
from sample import SAMPLE

from tare.detect import detect
from tare.plugins import active
from tare.plugins.python import PythonPlugin, ruff_cap


def test_python_metrics(tmp_path: Path) -> None:
    root = init(tmp_path / "repo")
    commit(root, "2026-01-01T10:00:00", SAMPLE)
    layout = detect(root)

    found = PythonPlugin().collect(layout)

    assert [plugin.name for plugin in active(layout)] == ["python"]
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
