"""
A project's `.fact/` laid over its base (`extends` in `.fact/project.yaml`, `fact.core.project_extends`).

`combine` builds the effective `.fact/`: the base's `workflows/`, `scorers/`, `hooks/`, `prompts/` and `templates/`, then the
project's whole `.fact/` on top, so a project file at a base file's path replaces it whole and `project.yaml`,
`repo.yaml`, `schedules/` and `sandboxes/` are only ever the project's. Its config version is `combined_version`: the
base's tree hash and the project's `.fact/` tree hash together, so either moving makes a new version.

`python -m fact.sdk.check .fact` checks the combined tree too (`checked_tree`): `stock` is fact's own `.fact/` of the
fact running the check (its source checkout's, else the commit it was installed from with `uvx`/`pip` from git,
fetched once), a repository at a ref is fetched with the git credentials of the environment (a public one needs
none). The worker resolves and fetches bases itself, by its own rules (`fact.worker.bases`), then calls `combine`.
"""

import hashlib
import importlib.metadata
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from fact.core.project_extends import BASE_FOLDERS, FACT_DIR, STOCK, ExtendsConfig, names_a_base, read_extends
from fact.core.settings import REPO_ROOT
from fact.sdk.check_experiments import base_problems

__all__ = [
    "ExtendsError",
    "checked_tree",
    "combine",
    "combined_version",
    "extract_tree",
    "github_url",
    "installed_commit",
]

FACT_DISTRIBUTION = "fact-sdk"  # the distribution whose install records the commit `stock` is read at
FACT_REPOSITORY = "https://github.com/Kahncode/fact.git"
GIT_TIMEOUT_S = 300


class ExtendsError(RuntimeError):
    """A project's base cannot be read or used: unreachable, itself extending a base, or of no known stock."""


def github_url(repo: str) -> str:
    return f"https://github.com/{repo}.git"


def combined_version(base_tree: str, home_tree: str) -> str:
    """Return the config version of a project extending a base: one hash of both trees, as long as a git SHA-1."""
    return hashlib.sha1(f"extends {base_tree} {home_tree}".encode(), usedforsecurity=False).hexdigest()


def combine(project_fact: Path, base_fact: Path, dest_fact: Path) -> None:
    """
    Write the effective `.fact/` at `dest_fact` (which must not exist): the base's `BASE_FOLDERS`, the project's over.

    A base that itself names a base (an `extends` in its own `project.yaml`) is refused: one level only; so is one
    whose files call `self.experiment` (`fact.sdk.check_experiments`): a base carries no experiment.
    """
    if names_a_base(base_fact):
        msg = f"the base at {base_fact} itself extends a base (`extends` in its project.yaml): a base extends nothing"
        raise ExtendsError(msg)
    if problems := base_problems(base_fact):
        msg = "the base carries an experiment: " + "; ".join(f"{p} (line {p.line})" for p in problems)
        raise ExtendsError(msg)
    dest_fact.mkdir(parents=True)
    for name in BASE_FOLDERS:
        if (base_fact / name).is_dir():
            shutil.copytree(base_fact / name, dest_fact / name, dirs_exist_ok=True)
    shutil.copytree(project_fact, dest_fact, dirs_exist_ok=True)


def extract_tree(repo: Path, tree: str, dest: Path) -> None:
    """Write the files of git tree (or commit) `tree` of the repository at `repo` (bare or not) into `dest`, created."""
    archive = dest.with_name(f".{dest.name}.tar")
    _git(["-C", str(repo), "archive", "--format=tar", "-o", str(archive), tree], dest.parent)
    try:
        dest.mkdir()
        with tarfile.open(archive) as tar:
            tar.extractall(dest, filter="data")  # nothing outside `dest`, no device file
    finally:
        archive.unlink(missing_ok=True)


def _git(args: list[str], cwd: Path) -> str:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        done = subprocess.run(  # noqa: S603 - git on PATH, with arguments fact builds
            ["git", *args],  # noqa: S607
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        msg = f"git {' '.join(args)}: {exc}"
        raise ExtendsError(msg) from exc
    if done.returncode != 0:
        msg = f"git {' '.join(args)} failed ({done.returncode}): {(done.stderr or done.stdout).strip()}"
        raise ExtendsError(msg)
    return done.stdout.strip()


def _fetched(url: str, ref: str, path: str, work: Path) -> Path:
    """Fetch `ref` of `url` into a new repository under `work` and extract its `path` folder; that folder."""
    repo = work / "base.git"
    _git(["init", "--quiet", "--bare", str(repo)], work)
    _git(["--git-dir", str(repo), "fetch", "--quiet", "--depth", "1", url, ref], work)
    try:
        tree = _git(["--git-dir", str(repo), "rev-parse", "--verify", f"FETCH_HEAD:{path}"], work)
    except ExtendsError as exc:
        msg = f"{url} at {ref} has no {path}/ folder"
        raise ExtendsError(msg) from exc
    extract_tree(repo, tree, work / "base")
    return work / "base"


def installed_commit() -> tuple[str, str] | None:
    """Return the (repository URL, commit) fact's SDK was installed from with git, None for any other install."""
    try:
        text = importlib.metadata.distribution(FACT_DISTRIBUTION).read_text("direct_url.json")
    except importlib.metadata.PackageNotFoundError:
        return None
    try:
        data = json.loads(text or "{}")
    except ValueError:
        return None
    commit = (data.get("vcs_info") or {}).get("commit_id")
    url = str(data.get("url", "")).removeprefix("git+")
    return (url or FACT_REPOSITORY, commit) if commit else None


def _stock(work: Path, root: Path = REPO_ROOT) -> Path:
    """Return fact's own `.fact/` of the fact running: its source checkout's, else its install commit's, fetched."""
    if (root / FACT_DIR / "workflows").is_dir() and (root / "sdk").is_dir():
        return root / FACT_DIR
    installed = installed_commit()
    if installed is None:
        msg = (
            "`extends: stock` is fact's own .fact/ of the fact running the check, which was not installed from git: "
            f"run it from fact's source, or with `uvx --from 'fact-sdk @ git+{FACT_REPOSITORY}@main#subdirectory=sdk'`"
        )
        raise ExtendsError(msg)
    url, commit = installed
    return _fetched(url, commit, FACT_DIR, work)


@contextmanager
def checked_tree(fact_dir: Path, remote_url: Callable[[str], str] = github_url) -> Iterator[Path]:
    """
    Yield the `.fact/` to check: `fact_dir` itself without `extends`, else it laid over its base in a temporary folder.

    `ExtendsError` when the base cannot be read, `ConfigError` when the `extends` itself is invalid.
    """
    extends = read_extends(fact_dir)
    if extends is None:
        yield fact_dir
        return
    with tempfile.TemporaryDirectory(prefix="fact-extends-") as folder:
        work = Path(folder)
        if extends == STOCK:
            base = _stock(work)
        else:
            assert isinstance(extends, ExtendsConfig)  # noqa: S101 - the only other form
            base = _fetched(remote_url(extends.repo), extends.ref, extends.path, work)
        combined = work / "combined" / FACT_DIR
        combine(fact_dir, base, combined)
        yield combined
