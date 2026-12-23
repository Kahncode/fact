"""
Write a new project's own `.fact/` where a repository lacks it: `python -m fact.sdk.scaffold` (or `fact-scaffold`).

It runs by the step protocol, as a `Script` step would: its input (`fact.core.onboarding.ScaffoldInput`: the project,
its home and the person's choices) is the JSON file `FACT_INPUT` names, its result (`ScaffoldResult`) goes to
`FACT_RESULT`.

It writes the starter `.fact/` onboarding's prompt gives (`fact.core.starter_config`): `project.yaml` extending the
stock, with the choices, and `repo.yaml`, nothing else. Each file is written only where the clone has none, so a
`.fact/` a person wrote keeps every file of its own. It commits what it wrote and returns the files.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

from fact.core.onboarding import ScaffoldInput, ScaffoldResult
from fact.core.project_config import FACT_DIR
from fact.core.starter_config import starter_files
from fact.core.step_protocol import INPUT_ENV, RESULT_ENV

COMMIT_MESSAGE = "chore(fact): add fact's config, extending fact's stock workflows"


def write_missing(clone: Path, files: dict[str, str]) -> list[str]:
    """Write each file the clone's `.fact/` lacks; return their paths."""
    written: list[str] = []
    for name, text in files.items():
        path = clone / FACT_DIR / name
        if path.exists():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        written.append(f"{FACT_DIR}/{name}")
    return written


def _git(clone: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=clone, capture_output=True, text=True, check=True)  # noqa: S603, S607


def scaffold(clone: Path, spec: ScaffoldInput) -> ScaffoldResult:
    """Write the missing files in `clone`'s `.fact/`, commit them, and return them."""
    written = write_missing(clone, starter_files(spec))
    if written:
        _git(clone, "add", "--", *written)
        _git(clone, "commit", "--no-verify", "-m", COMMIT_MESSAGE)
    return ScaffoldResult(written=written)


def main() -> int:
    """Run by the step protocol: the input from `FACT_INPUT`, the result to `FACT_RESULT`."""
    spec = ScaffoldInput.model_validate_json(Path(os.environ[INPUT_ENV]).read_text(encoding="utf-8"))
    try:
        result = scaffold(Path.cwd(), spec)
    except subprocess.CalledProcessError as exc:
        sys.stderr.write(f"{' '.join(map(str, exc.cmd))} failed: {exc.stderr or ''}\n")  # the step's log says why
        return 1
    Path(os.environ[RESULT_ENV]).write_text(json.dumps(result.model_dump(mode="json")), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
