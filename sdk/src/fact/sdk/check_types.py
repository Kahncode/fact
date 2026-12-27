"""
The types half of `fact.sdk.check`: ty on the Python files of a `.fact/` (its workflows, scorers and hooks).

A misspelt field or step option imports and derives its manifest like any other code, and would fail only in the middle
of a run. ty finds it from the types `fact.sdk` declares (`fact.sdk.steps.Step.__get__` types each step's call).

ty is a dependency of `fact-sdk` at an exact version, so nothing is downloaded here. fact chooses its settings, `RULES`
among them, never the project: the files are copied into a temporary folder and checked there, away from any `ty.toml`
or `pyproject.toml`, with the machine's own ty settings left out. The copy is a package of a valid name (`.fact` is
none), so a hook's relative import (`from ..workflows.standard import Standard`) finds the workflow it names.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from fact.core.project_config import FACT_DIR
from fact.sdk.check_source import ALLOWED_MODULE, HOOKS_DIR, SCORERS, WORKFLOWS, Problem

# The rules that refuse a `.fact/`: each names a mistake that fails, or does the wrong thing, when its line runs. Any
# other of ty's (warnings, deprecations, style, declarations it finds inconsistent) refuses nothing.
RULES = (
    # a field, method or name that does not exist, or on a value that may be None
    "missing-attribute",
    "missing-union-attribute",
    "unresolved-reference",
    # a call's arguments: unknown, missing, one too many, given twice, of the wrong type
    "unknown-argument",
    "missing-argument",
    "too-many-positional-arguments",
    "parameter-already-assigned",
    "positional-only-parameter-as-kwarg",
    "invalid-argument-type",
    "no-matching-overload",
    # a return that is not what the function says
    "invalid-explicit-return",
    "invalid-implicit-return",
    # a value used as what it is not, None included
    "invalid-await",
    "invalid-context-manager",
    "not-callable",
    "not-iterable",
    "not-subscriptable",
    "unsupported-operator",
)
UNRESOLVED_IMPORT = "import-not-found"  # no finding (the check imports every file), but for `fact.sdk` itself
CHECKED_FOLDERS = (WORKFLOWS, SCORERS, HOOKS_DIR)
PACKAGE = "project"  # the copied `.fact/`'s name: a package's, which `.fact` cannot be
TIMEOUT_S = 120
_FOUND = (0, 1)  # ty's exit codes when it checked the files: nothing found, or something
# What would bring another Python or the machine's own search path into the answer; ty's own variables are `TY_*`
_LEFT_OUT = frozenset({"PYTHONPATH", "VIRTUAL_ENV", "CONDA_PREFIX"})


class TypeCheckError(RuntimeError):
    """The types could not be checked, which says nothing of the project: ty is missing, failed or did not end."""


def type_problems(fact_dir: Path) -> list[Problem]:
    """Check the types of the Python files of `fact_dir`; a problem per finding, `TypeCheckError` when ty cannot run."""
    with tempfile.TemporaryDirectory(prefix="fact-types-") as folder:
        root = Path(folder).resolve()
        if not _copy(fact_dir, root / PACKAGE):
            return []
        (root / "ty.toml").write_text(_settings(), encoding="utf-8")
        findings = _run_ty(root)
    problems: list[Problem] = []
    for finding in findings:
        rule, said = finding["check_name"], finding["description"].removeprefix(f"{finding['check_name']}: ")
        if rule == UNRESOLVED_IMPORT and f"`{ALLOWED_MODULE}`" in said:  # every type would be unknown, and pass
            msg = f"ty cannot find {ALLOWED_MODULE} in {sys.prefix}, so it cannot check the types of {FACT_DIR}/"
            raise TypeCheckError(msg)
        if rule in RULES:
            path = Path(finding["location"]["path"]).relative_to(PACKAGE).as_posix()
            problems.append(_problem(path, finding["location"]["positions"]["begin"]["line"], rule, said))
    return problems


def _problem(path: str, line: int, rule: str, said: str) -> Problem:
    fix = f"correct the line, or end it with `# ty: ignore[{rule}]` if ty is wrong about it"
    return Problem(f"{FACT_DIR}/{path}", f"line {line}: {said} ({rule}): {fix}", line)


def _copy(fact_dir: Path, package: Path) -> int:
    """Copy the Python files of the checked folders into `package`; how many there are."""
    files = [path for name in CHECKED_FOLDERS for path in (fact_dir / name).rglob("*.py") if path.is_file()]
    for path in files:
        copy = package / path.relative_to(fact_dir)
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, copy)
    return len(files)


def _settings() -> str:
    """Return the `ty.toml` of the copy: `RULES` and nothing else, and the same answer on every machine."""
    rules = {"all": "ignore", **dict.fromkeys((*RULES, UNRESOLVED_IMPORT), "error")}
    return "\n".join(
        [
            "[environment]",
            f'python-version = "{sys.version_info.major}.{sys.version_info.minor}"',
            'python-platform = "linux"',
            "[src]",
            "respect-ignore-files = false",
            "[analysis]",
            "respect-type-ignore-comments = false",  # an ignore names ty's rule, as the problem says
            "[rules]",
            *(f'{rule} = "{level}"' for rule, level in rules.items()),
            "",
        ]
    )


def _ty() -> str:
    """Return the path of the ty installed with `fact-sdk`."""
    try:
        from ty import find_ty_bin  # noqa: PLC0415 - missing, the check says so instead of not starting

        return find_ty_bin()
    except (ImportError, FileNotFoundError) as exc:
        msg = (
            f"ty is not installed beside fact-sdk in {sys.prefix}, so the types of {FACT_DIR}/ cannot be checked: "
            "install fact-sdk again with its dependencies (`uv sync` in a checkout of fact, `fact runner update` on an "
            "installed runner)"
        )
        raise TypeCheckError(msg) from exc


def _run_ty(root: Path) -> list[dict[str, Any]]:
    """Run ty on the copy at `root`, against the packages of this Python; its findings, as its JSON format gives them."""
    env = {name: value for name, value in os.environ.items() if not name.startswith("TY_") and name not in _LEFT_OUT}
    env |= {"XDG_CONFIG_HOME": str(root), "APPDATA": str(root)}  # where ty reads a person's own settings
    argv = [_ty(), "check", "--project", str(root), "--python", sys.prefix, "--output-format", "gitlab"]
    try:
        done = subprocess.run(  # noqa: S603 - the installed ty, with arguments fact builds
            argv, cwd=root, env=env, capture_output=True, encoding="utf-8", timeout=TIMEOUT_S, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        msg = f"ty could not check the types of {FACT_DIR}/: {exc}"
        raise TypeCheckError(msg) from exc
    if done.returncode not in _FOUND:
        msg = f"ty could not check the types of {FACT_DIR}/ ({done.returncode}): {(done.stderr or done.stdout).strip()}"
        raise TypeCheckError(msg)
    return json.loads(done.stdout)
