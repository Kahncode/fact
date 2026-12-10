"""`tare collect` end to end, with the real measuring tools (scc, jscpd) and libraries."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from repos import commit, init
from sample import SAMPLE, VENDOR

from tare.cli import main

pytestmark = pytest.mark.usefixtures("requires_tools")
DAY = "2026-01-01"
EXCLUDE_VENDOR = "exclude: [vendor/]\n"


def collect(root: Path, data: Path) -> dict[str, Any]:
    assert main(["collect", "--repo", str(root), "--data", str(data), "--until", DAY]) == 0
    return json.loads((data / f"{DAY}.json").read_text(encoding="utf-8"))


def repository(path: Path, files: dict[str, str]) -> Path:
    root = init(path)
    commit(root, f"{DAY}T10:00:00", files)
    return root


def test_a_snapshot_holds_every_metric_with_no_config(tmp_path: Path) -> None:
    root = repository(tmp_path / "repo", {**SAMPLE, **VENDOR})

    found = collect(root, tmp_path / "data")

    assert found["date"] == DAY
    assert set(found["tools"]) >= {"complexipy", "deptry", "git", "jscpd", "knip", "lizard", "scc", "type-coverage"}
    assert set(found["layout"]) >= {"languages", "modules", "tests", "generated", "docs"}
    lines = found["lines"]
    assert {"Python", "TypeScript", "Markdown"} <= set(lines["by_language"])
    assert set(lines["by_module"]) == {".", "web"}
    assert lines["by_category"]["test"]["files"] == 2
    assert sum(lines["file_size"]["distribution"].values()) == lines["by_category"]["app"]["files"] + 2
    assert lines["by_language"]["Python"]["categories"]["app"]["code"] > 0
    assert found["functions"]["functions"] > 0
    assert found["functions"]["cyclomatic"]["max"] == 3
    assert found["duplication"]["blocks"] >= 1
    assert found["duplication"]["percentage"] > 0
    assert found["git"]["commits"] == 1
    assert set(found["markdown"]["agent_instructions"]["files"]) == {"AGENTS.md", "CLAUDE.md", "vendor/AGENTS.md"}
    python = found["plugins"]["python"]
    assert set(python) == {
        "files",
        "cognitive_complexity",
        "dead_code",
        "suppressions",
        "complexity_cap",
        "type_looseness",
        "dependencies",
        "import_graph",
    }
    assert set(found["plugins"]["typescript"]["projects"]) == {"web"}


def test_an_excluded_folder_is_left_out_of_every_count(tmp_path: Path) -> None:
    with_vendor = repository(tmp_path / "with", {**SAMPLE, **VENDOR, "tare.yaml": EXCLUDE_VENDOR})
    without_vendor = repository(tmp_path / "without", {**SAMPLE, "tare.yaml": EXCLUDE_VENDOR})
    unexcluded = repository(tmp_path / "unexcluded", {**SAMPLE, **VENDOR, "tare.yaml": "exclude: []\n"})

    excluded = collect(with_vendor, tmp_path / "data-with")
    absent = collect(without_vendor, tmp_path / "data-without")
    counted = collect(unexcluded, tmp_path / "data-unexcluded")

    assert excluded["layout"]["excluded"] == {"files": 4, "paths": ["vendor/"]}
    for metric in ("lines", "functions", "duplication", "markdown", "plugins", "git"):
        assert excluded[metric] == absent[metric], metric
        assert counted[metric] != absent[metric], metric  # vendor/ adds to each, so the test proves something


def test_today_is_the_default_last_day(tmp_path: Path) -> None:
    root = repository(tmp_path / "repo", SAMPLE)
    data = tmp_path / "data"

    assert (
        main(["collect", "--repo", str(root), "--data", str(data), "--since", datetime.now(UTC).date().isoformat()])
        == 0
    )

    assert len(list(data.glob("*.json"))) == 1
