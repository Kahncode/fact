"""`scripts/docs_inert.py` refuses any read of `docs/` and passes on prose about it (AGENTS.md, `docs/` is inert)."""

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "docs_inert.py"


def run(root: Path, *files: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, str(SCRIPT), "--root", str(root), *files]
    return subprocess.run(command, capture_output=True, text=True, check=False, timeout=30)  # noqa: S603


def test_the_repository_reads_nothing_under_docs() -> None:
    result = run(SCRIPT.parents[1])
    assert result.returncode == 0, result.stderr


READS = [
    ("scripts/build.py", 'ROOT = Path(__file__).resolve().parents[1]\nTOKENS = ROOT / "docs" / "tokens.json"\n'),
    ("scripts/build.py", 'import json\n\nDATA = json.loads(open("docs/data.json").read())\n'),
    ("scripts/build.py", "from docs.spec import rules\n"),
    ("web/src/tokens.ts", 'import tokens from "../../docs/web/tokens.json";\n'),
    ("site/package.json", '{"scripts": {"build": "node ../docs/build.mjs"}}\n'),
    (".github/workflows/ci.yaml", 'on:\n  push:\n    paths: ["docs/web/tokens.json"]\n'),
    ("pyproject.toml", '[tool.pytest.ini_options]\ntestpaths = ["docs/tests"]\n'),
    ("docker/api.Dockerfile", "FROM python\nCOPY docs /srv/docs\n"),
    ("web/index.html", '<link rel="stylesheet" href="../docs/web/page.css">\n'),
]


@pytest.mark.parametrize(("name", "text"), READS, ids=[f"{n}:{t.splitlines()[-1]}" for n, t in READS])
def test_a_read_of_docs_fails(tmp_path: Path, name: str, text: str) -> None:
    file = tmp_path / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")
    result = run(tmp_path, name)
    assert result.returncode == 1
    assert f"{name}:{len(text.splitlines())}:" in result.stderr


PROSE = [
    ("scripts/build.py", '"""Build it (`docs/spec/20-site.md`)."""\n\n# from docs/web/tokens.json\nX = "docs/x.md"\n'),
    ("scripts/build.py", 'def commit(clone):\n    (clone / "docs/plan.md").write_text("x")\n'),
    ("scripts/build.py", 'HERE = Path(__file__).parent\nOTHER = HERE / "docs" / "x.md"\n'),  # scripts/docs, not docs/
    ("web/src/a.ts", '// docs/web/DESIGN.md\nconst url = "https://github.com/o/r/blob/main/docs/spec";\n'),
    ("web/src/a.ts", 'import { DOCS } from "@/lib/docs";\nconst project = "docs";\n'),
    (".github/workflows/ci.yaml", 'on:\n  push:\n    paths-ignore: ["docs/**"]  # docs/spec/x.md\n'),
    ("site/src/data/links.yaml", "docs: /docs/\n"),
    ("docker/api.Dockerfile", "# The api image (docs/deploy.md)\nFROM python\n"),
]


@pytest.mark.parametrize(("name", "text"), PROSE)
def test_prose_and_other_folders_pass(tmp_path: Path, name: str, text: str) -> None:
    file = tmp_path / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")
    result = run(tmp_path, name)
    assert result.returncode == 0, result.stderr
