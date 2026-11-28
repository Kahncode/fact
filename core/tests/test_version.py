"""fact's one version and the `fact` ranges projects declare against it."""

import importlib.metadata
import tomllib

import pytest
from fact.core.settings import REPO_ROOT
from fact.core.version import VERSION, breaking_bump, bump, in_range, parse_range

PACKAGES = ("fact-core", "fact-api", "fact-worker", "fact-sdk", "fact-cli")


def test_every_workspace_package_has_the_root_version() -> None:
    root = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]

    assert root == VERSION
    assert {importlib.metadata.version(p) for p in PACKAGES} == {root}


@pytest.mark.parametrize(
    ("spec", "version", "included"),
    [
        ("~0.1", "0.1.0", True),
        ("~0.1", "0.1.9", True),
        ("~0.1", "0.2.0", False),
        ("~0.1.3", "0.1.2", False),
        ("^0.2", "0.2.5", True),
        ("^0.2", "0.3.0", False),
        ("^1.2", "1.9.0", True),
        ("^1.2", "2.0.0", False),
        (">=0.1 <0.3", "0.2.4", True),
        (">= 0.1 < 0.3", "0.3.0", False),
        ("0.1", "0.1.7", True),
        ("0.1.2", "0.1.3", False),
        ("~0.2 || ~0.1", "0.1.1", True),
    ],
)
def test_in_range(spec: str, version: str, included: bool) -> None:  # noqa: FBT001
    assert in_range(spec, version) is included


@pytest.mark.parametrize("spec", ["", "~", "latest", "~0.x", ">=0.1 ||"])
def test_invalid_range_is_refused(spec: str) -> None:
    with pytest.raises(ValueError, match="invalid fact range"):
        parse_range(spec)


def test_bump_names_the_part_that_moved() -> None:
    assert [bump("0.1.0", v) for v in ("0.1.1", "0.2.0", "1.0.0", "0.1.0", "0.0.9")] == [
        "patch",
        "minor",
        "major",
        None,
        None,
    ]
    assert (breaking_bump("0.4.2"), breaking_bump("1.0.0")) == ("minor", "major")
