"""
The git side of loading a home: its default branch's SHA, a pinned clone of it, the `.fact/` tree at a SHA.

The three commands reaching the home (`ls-remote`, `clone`, `fetch`) run with the machine's own git login first, then,
when GitHub refuses it, with the API's read token of the home (`fact.worker.remote_git`).
"""

import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from fact.core.logging import get_logger
from fact.core.project_config import FACT_DIR
from fact.core.refusals import RefusalClass
from fact.core.settings import REPO_ROOT
from fact.worker.host_git import run_git
from fact.worker.load_errors import IncompatibleProjectError, WorkflowLoadError, git_error
from fact.worker.read_token import ReadToken
from fact.worker.remote_git import remote_git
from fact.worker.runners.workspace_files import make_writable_and_retry

log = get_logger(__name__)

UNKNOWN_FACTORY = "unknown"  # the factory is not a git checkout
_SHA = re.compile(r"^[0-9a-f]{40}$")
_TREE = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")  # SHA-1, or SHA-256 in a repository using it


@dataclass(frozen=True)
class Home:
    """A project's home as git reaches it: its repository, clone URL, and what asks the API for its read token."""

    project: str
    repo: str  # `owner/name`
    url: str
    read_token: ReadToken | None = None

    async def git(self, args: list[str], cwd: Path) -> str:
        """Run a git command reaching the home, with the API's token once GitHub refuses the machine's login."""

        async def token() -> str | None:
            return await self.read_token(self.project, self.repo) if self.read_token is not None else None

        return (await remote_git(args, cwd, env=None, token=token, refused=self._refused)).strip()

    def _refused(self, why: str) -> WorkflowLoadError:
        msg = (
            f"project {self.project}: cannot read its home {self.repo} ({why}). Neither this machine's git login nor "
            "fact's GitHub App reaches it: give the App access to the repository"
        )
        return WorkflowLoadError(msg, refusal_class=RefusalClass.ACCESS, subject=self.repo)


async def _git(args: list[str], cwd: Path) -> str:
    code, lines = await run_git(args, cwd)
    if code != 0:
        raise git_error(args, cwd, code, lines)
    return "\n".join(lines).strip()


FACTORY_SHA_VAR = "FACT_FACTORY_SHA"  # the SHA an image was built from, which has no `.git` (`docs/guides/deploy.md`)


async def factory_sha(root: Path = REPO_ROOT) -> str:
    """Return `FACT_FACTORY_SHA` when set, else the factory checkout's HEAD SHA, or `unknown` when it is neither."""
    if _SHA.match(pinned := os.environ.get(FACTORY_SHA_VAR, "").strip()):
        return pinned
    code, lines = await run_git(["rev-parse", "--verify", "HEAD"], root)
    sha = lines[0].strip() if code == 0 and lines else ""
    if not _SHA.match(sha):
        log.warning("factory_sha_unknown", root=str(root))
        return UNKNOWN_FACTORY
    return sha


async def default_branch_sha(home: Home, cwd: Path) -> str:
    """Return the SHA the remote's `HEAD` (its default branch) points at."""
    for line in (await home.git(["ls-remote", home.url, "HEAD"], cwd)).splitlines():
        sha, _, ref = line.partition("\t")
        if ref.strip() == "HEAD" and _SHA.match(sha):
            return sha
    msg = f"{home.url} has no default branch (empty repository?): push a default branch with its {FACT_DIR}/ folder"
    raise WorkflowLoadError(msg, refusal_class=RefusalClass.PROJECT)


async def pinned_checkout(home: Home, pinned_dir: Path, sha: str) -> Path:
    """Create, or reuse, a clone of the home detached at `sha`, at `pinned_dir/projects/<project>/<sha>`."""
    path = pinned_dir / "projects" / home.project / sha
    if (path / ".git").exists():
        code, lines = await run_git(["rev-parse", "HEAD"], path)
        if code == 0 and lines and lines[0].strip() == sha:
            os.utime(path)  # in use again: the runner's cleanup keeps it until a generation names it
            return path
        log.warning("pinned_checkout_replaced", project=home.project, path=str(path))
    # A leading dot: never a SHA, so a clone cut short is never taken; the pid: two workers never share one folder.
    # Its own paths may pass Windows' 260-character limit: `run_git` turns `core.longpaths` on.
    partial = path.with_name(f".{sha[:12]}.{os.getpid()}.clone")
    for stale in (partial, path):
        if stale.exists():
            shutil.rmtree(stale, onexc=make_writable_and_retry)
    path.parent.mkdir(parents=True, exist_ok=True)
    await home.git(["clone", "--no-checkout", home.url, str(partial)], path.parent)
    await _git(["checkout", "--detach", sha], partial)
    try:
        partial.rename(path)
    except OSError:  # another worker's clone of the same SHA landed first: take it
        if not (path / ".git").exists():
            raise
        shutil.rmtree(partial, onexc=make_writable_and_retry)
    return path


async def config_tree(home: Home, checkout: Path, sha: str) -> str:
    """
    Return the `.fact/` tree hash at `sha`, fetched into an existing clone of the home: no checkout, nothing imported.

    `sha` is the default branch's head (`default_branch_sha`), so fetching the remote's `HEAD` brings it.
    """
    await home.git(["fetch", "--quiet", home.url, "HEAD"], checkout)
    return await config_version_of(checkout, sha)


async def config_version_of(checkout: Path, sha: str) -> str:
    """Return the git tree hash of `.fact/` at `sha`: the same for every commit that leaves `.fact/` as it is."""
    code, lines = await run_git(["rev-parse", "--verify", "--quiet", f"{sha}:{FACT_DIR}"], checkout)
    tree = lines[0].strip() if code == 0 and lines else ""
    if _TREE.match(tree):
        return tree
    await _git(["rev-parse", "--verify", f"{sha}^{{commit}}"], checkout)  # a commit it lacks is git's to say
    msg = f"{checkout}: no {FACT_DIR}/ folder at {sha}: add one to the home's default branch (`fact.sdk.check`)"
    raise IncompatibleProjectError(msg)
