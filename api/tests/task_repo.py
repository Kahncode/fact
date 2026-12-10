"""
Project `acme`: a checkout holding its `.fact/`, its tasks the issues of `acme/app` (`acme_issues`, a fake GitHub).

The issues, in start order: #4 and #5 (ready), #6 (ready, complex, depends on #1, done) and #7 (ready, waits on #6).
#9 is no issue at all.
"""

import shutil
from pathlib import Path

PROJECT = "acme"
TASK_REPO = "acme/app"
PROJECT_YAML = f"""name: acme
fact: "~0.16"
repositories:
  - full_name: acme/home
    role: backend
task_source:
  type: github
  repo: {TASK_REPO}
workflows:
  default: standard
runner_pool: local
experiments:  # every run gets `always`; `rare` (one run in a trillion) leaves it the default
  always:
    variants:
      "on": {{probability: 1, payload: {{key: value}}}}
  rare:
    variants:
      "on": {{probability: 0.000000000001}}
"""


DONE, NEXT, LATER, DEEP, WAITING, MISSING = 1, 4, 5, 6, 7, 9


def write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def make_checkout(tmp_path: Path) -> Path:
    """Write acme's checkout: its `.fact/project.yaml`; its tasks are issues, not files."""
    work = tmp_path / "work"
    write(work, {".fact/project.yaml": PROJECT_YAML})
    return work


def copy_checkout(template: Path, tmp_path: Path) -> Path:
    """Copy a `make_checkout` result into `tmp_path`."""
    work = tmp_path / "work"
    shutil.copytree(template, work)
    return work
