"""
A project's base (`extends` in its `.fact/project.yaml`), resolved to a SHA and its tree on the runner's disk.

`stock` is fact's own `.fact/` at the factory SHA of the generation loading the project: read from the factory checkout
when it holds that commit (a pinned checkout, `fact dev`'s source tree), else fetched once from `upgrade.repository`
into the bases store; it needs no poll. A repository at a ref (`ExtendsConfig`) has its ref resolved with
`git ls-remote` (`head`), once per base and config round whatever the number of projects naming it (`new_round`
starts a round), and its commit fetched into the store once per SHA. The store is part of the runner's repository
cache, `<data_dir>/repos/bases/`: one bare repository per base repository (`<owner>.<name>.git`) and each base tree
extracted once, by its tree hash (`trees/<tree>/`), which nothing writes again.

Access (`docs/spec/06-workflow-authoring.md`, Shared workflows): git runs with no credential of the machine (no helper,
no prompt), so a public base is read without one; when git is refused, `token` asks the API for a read token of the
App installation of the home's own account, narrowed to the base (`POST /api/v1/runner/projects/{project}/base-token`),
and a base fact cannot read even so is an `access` refusal. A ref is never interpreted: a full SHA is taken as is,
anything else is what `ls-remote` lists under that name (`refs/heads/`, `refs/tags/`, peeled).
"""

import asyncio
import os
import re
import shutil
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

import httpx
from fact.core.config_files import ConfigError
from fact.core.project_extends import FACT_DIR, STOCK, Extends, ExtendsConfig, read_extends
from fact.core.refusals import RefusalClass
from fact.core.settings import REPO_ROOT, Settings
from fact.sdk.extends import ExtendsError, combine, combined_version, extract_tree
from fact.worker.git_push import run_git
from fact.worker.git_token import GITHUB_URL, push_config, redactor
from fact.worker.load_errors import BASE as BASE_CAUSE
from fact.worker.load_errors import IncompatibleProjectError, WorkflowLoadError, git_error
from fact.worker.runners.workspace_files import make_writable_and_retry

BASES_SUBDIR = Path("repos") / "bases"  # under `data_dir`: the runner's repository cache
COMBINED_DIR = "fact-extends"  # in a home clone's `.git/`: each combined `.fact/`, by config version
_SHA = re.compile(r"^[0-9a-f]{40}$")

BaseToken = Callable[[str, str], Awaitable[str | None]]  # (project, base `owner/name`) to a read token, None: none


@dataclass(frozen=True)
class BaseVersion:
    """The base a version was loaded on: its repository (`stock` for fact's own), ref, folder, SHA and tree hash."""

    repo: str
    ref: str | None  # None: `stock`, at the factory SHA
    path: str
    sha: str
    tree: str

    @property
    def stock(self) -> bool:
        return self.ref is None

    @property
    def pinned_sha(self) -> str | None:
        """The SHA a later start must load it at, None for `stock` (the generation's factory SHA already says it)."""
        return None if self.stock else self.sha


def _store_name(repo: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", repo.replace("/", ".")).lower()


def _access_error(project: str, repo: str, detail: str) -> WorkflowLoadError:
    msg = (
        f"project {project}: cannot read its base {repo} ({detail}). fact reads a public base without a token and a "
        "private one only through the GitHub App installation of the home's own account: make the base public, "
        "or move it to that account and give the App access to it"
    )
    return WorkflowLoadError(msg, refusal_class=RefusalClass.ACCESS, cause=BASE_CAUSE, subject=repo)


class Bases:
    """Resolves and fetches the bases of a process's projects; its ref heads are kept for one config round."""

    def __init__(
        self,
        store: Path,
        remote_url: Callable[[str], str],
        *,
        token: BaseToken | None = None,
        factory_root: Path = REPO_ROOT,
        factory_repository: str = "https://github.com/Kahncode/fact.git",
    ) -> None:
        self._store, self._remote_url, self._token = store, remote_url, token
        self._factory_root, self._factory_repository = factory_root, factory_repository
        self._heads: dict[tuple[str, str], str] = {}  # (base, ref) to its SHA, this round
        self._extends: dict[str, ExtendsConfig] = {}  # project to the repository base it last named
        self.ls_remotes = 0  # `ls-remote`s run, for the round's own accounting (logs, tests)

    @classmethod
    def of(cls, settings: Settings, remote_url: Callable[[str], str], token: BaseToken | None = None) -> Bases:
        return cls(
            settings.data_dir / BASES_SUBDIR,
            remote_url,
            token=token,
            factory_repository=settings.upgrade.repository,
        )

    def new_round(self) -> None:
        """Forget the ref heads read: each base's ref is asked once again in the next round."""
        self._heads.clear()

    def forget(self, project: str) -> None:
        """Forget the project's repository base: its version names none any more."""
        self._extends.pop(project, None)

    async def moved(self, project: str) -> str | None:
        """Return the SHA its repository base's ref points at now (asked once per round), None without one."""
        extends = self._extends.get(project)
        return None if extends is None else await self.head(project, extends)

    async def head(self, project: str, extends: ExtendsConfig) -> str:
        """Resolve the base's ref to a SHA: a full SHA as is, else `git ls-remote`, once per base and round."""
        if _SHA.match(extends.ref):
            return extends.ref
        key = (extends.repo.lower(), extends.ref)
        if key not in self._heads:
            self._store.mkdir(parents=True, exist_ok=True)
            self.ls_remotes += 1
            out = await self._remote(project, extends.repo, ["ls-remote", self._remote_url(extends.repo)], self._store)
            self._heads[key] = _ref_sha(out, extends)
        return self._heads[key]

    async def resolve(
        self, project: str, extends: Extends, factory: str, *, sha: str | None = None
    ) -> tuple[BaseVersion, Path]:
        """
        Return the base `extends` names, at `sha` when given (a version a generation recorded), and its folder on disk.

        `stock` is at `factory`; a repository base at its ref's SHA now. Raise `WorkflowLoadError`: `access` when the base
        cannot be read, `project` when its folder is missing, `factory` when the factory has no SHA for `stock`.
        """
        if extends == STOCK:
            self.forget(project)
            return await self._stock(factory)
        assert isinstance(extends, ExtendsConfig)  # noqa: S101 - the only other form
        self._extends[project] = extends
        sha = sha or await self.head(project, extends)
        repo = self._store / f"{_store_name(extends.repo)}.git"
        if not await _has_commit(repo, sha):
            await self._fetch(project, extends, repo, sha)
        tree = await self._tree(repo, sha, extends.path, extends.repo)
        return BaseVersion(extends.repo, extends.ref, extends.path, sha, tree), await self._extracted(repo, tree)

    async def _stock(self, factory: str) -> tuple[BaseVersion, Path]:
        if not _SHA.match(factory):
            msg = "the factory is not a git checkout, so `extends: stock` has no SHA: run fact from a pinned checkout"
            raise WorkflowLoadError(msg, refusal_class=RefusalClass.FACTORY, cause="stock", subject=STOCK)
        repo = self._factory_root
        if not await _has_commit(repo, factory):  # an installed runner: fetched once per SHA
            repo = self._store / f"{STOCK}.git"
            if not await _has_commit(repo, factory):
                await _init(repo)
                await _git(["fetch", "--quiet", "--depth", "1", self._factory_repository, factory], repo)
        tree = await self._tree(repo, factory, FACT_DIR, STOCK)
        return BaseVersion(STOCK, None, FACT_DIR, factory, tree), await self._extracted(repo, tree)

    async def _fetch(self, project: str, extends: ExtendsConfig, repo: Path, sha: str) -> None:
        """Fetch the base's ref (or `sha` itself, when the ref moved on) into the store; keep it under `refs/fact/`."""
        await _init(repo)
        url = self._remote_url(extends.repo)
        if not _SHA.match(extends.ref):
            await self._remote(project, extends.repo, ["fetch", "--quiet", url, extends.ref], repo)
        if not await _has_commit(repo, sha):
            await self._remote(project, extends.repo, ["fetch", "--quiet", url, sha], repo)
        await _git(["update-ref", f"refs/fact/{sha}", sha], repo)

    async def _remote(self, project: str, base: str, args: list[str], cwd: Path) -> str:
        """Run a git command reaching the base: with no credential first, then with the API's token for it."""
        code, lines = await run_git(args, cwd, push_config(GITHUB_URL, None))
        if code == 0:
            return "\n".join(lines)
        first = git_error(args, cwd, code, lines)
        if first.refusal_class != RefusalClass.ACCESS:
            raise first
        token = await self._token(project, base) if self._token is not None else None
        if token is None:
            raise _access_error(project, base, "it is private, or does not exist") from first
        code, lines = await run_git(args, cwd, push_config(GITHUB_URL, token), redactor(token))
        if code != 0:
            raise _access_error(project, base, " ".join(lines)) from git_error(args, cwd, code, lines)
        return "\n".join(lines)

    async def _tree(self, repo: Path, sha: str, path: str, name: str) -> str:
        code, lines = await run_git(["rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}:{path}"], repo)
        tree = lines[0].strip() if code == 0 and lines else ""
        if not tree:
            msg = f"the base {name} has no {path}/ folder at {sha}"
            raise IncompatibleProjectError(msg, cause=BASE_CAUSE, subject=name)
        return tree

    async def _extracted(self, repo: Path, tree: str) -> Path:
        """Return the base tree's folder, extracted once (to a folder of its own, then renamed: never half of one)."""
        dest = self._store / "trees" / tree
        if dest.is_dir():
            return dest
        dest.parent.mkdir(parents=True, exist_ok=True)
        partial = dest.with_name(f".{tree}.{os.getpid()}")
        await asyncio.to_thread(_fresh, partial)
        try:
            await asyncio.to_thread(extract_tree, repo, tree, partial)
        except ExtendsError as exc:
            raise WorkflowLoadError(str(exc)) from exc
        await asyncio.to_thread(_land, partial, dest)
        return dest


def _ref_sha(listing: str, extends: ExtendsConfig) -> str:
    """Return the SHA `ls-remote` lists for the ref: a branch, else a tag (peeled), else the exact ref name."""
    found = dict(reversed(line.split("\t", 1)) for line in listing.splitlines() if "\t" in line)
    ref = extends.ref
    for name in (f"refs/heads/{ref}", f"refs/tags/{ref}^{{}}", f"refs/tags/{ref}", ref):
        sha = found.get(name, "").strip()
        if _SHA.match(sha):
            return sha
    msg = f"the base {extends.repo} has no ref {ref!r}: name a branch, a tag or a full SHA in `extends.ref`"
    raise IncompatibleProjectError(msg, cause=BASE_CAUSE, subject=extends.repo)


async def _git(args: list[str], cwd: Path) -> str:
    code, lines = await run_git(args, cwd)
    if code != 0:
        raise git_error(args, cwd, code, lines)
    return "\n".join(lines)


async def _has_commit(repo: Path, sha: str) -> bool:
    if not repo.exists():  # noqa: ASYNC240 - one stat, instant
        return False
    code, _ = await run_git(["cat-file", "-e", f"{sha}^{{commit}}"], repo)
    return code == 0


async def _init(repo: Path) -> None:
    if not (repo / "HEAD").exists():
        repo.parent.mkdir(parents=True, exist_ok=True)
        await _git(["init", "--quiet", "--bare", str(repo)], repo.parent)


def _fresh(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path, onexc=make_writable_and_retry)


def _land(partial: Path, dest: Path) -> None:
    """Rename `partial` to `dest`; another process's copy landed first: take it."""
    try:
        partial.rename(dest)
    except OSError:
        if not dest.is_dir():
            raise
        shutil.rmtree(partial, onexc=make_writable_and_retry)


def extends_of(checkout: Path) -> Extends | None:
    """Return the base the home's `.fact/project.yaml` names (None: none); an invalid `extends` refuses the version."""
    try:
        return read_extends(checkout / FACT_DIR)
    except ConfigError as exc:
        raise IncompatibleProjectError(str(exc), file=f"{FACT_DIR}/project.yaml", line=exc.line) from exc


async def combined_checkout(checkout: Path, home_tree: str, base: BaseVersion, base_dir: Path) -> tuple[Path, str]:
    """
    Return the folder holding the effective `.fact/` (the home's laid over the base) and its config version.

    It is `<home clone>/.git/fact-extends/<config version>/`, written once, so it goes with the home's pin.
    """
    version = combined_version(base.tree, home_tree)
    root = checkout / ".git" / COMBINED_DIR / version
    if (root / FACT_DIR).is_dir():
        return root, version
    partial = root.with_name(f".{version}.{os.getpid()}")
    await asyncio.to_thread(_fresh, partial)
    try:
        await asyncio.to_thread(combine, checkout / FACT_DIR, base_dir, partial / FACT_DIR)
    except ExtendsError as exc:
        msg = f"base {base.repo} at {base.sha}: {exc}"
        raise IncompatibleProjectError(msg, cause=BASE_CAUSE, subject=base.repo) from exc
    await asyncio.to_thread(_land, partial, root)
    return root, version


def api_base_token(http: httpx.AsyncClient, api_url: str) -> BaseToken:
    """Ask the API for a read token of a project's base (its runner's route); None when it refuses."""

    async def token(project: str, base: str) -> str | None:
        url = f"{api_url.rstrip('/')}/api/v1/runner/projects/{quote(project, safe='')}/base-token"
        try:
            response = await http.post(url, json={"repository": base})
        except httpx.HTTPError as exc:  # the API restarting: a `machine` failure, tried again next round
            msg = f"cannot ask the API for a token of the base {base}: {exc}"
            raise WorkflowLoadError(msg) from exc
        if response.status_code in {403, 404, 503}:
            return None
        if response.is_error:
            msg = f"cannot ask the API for a token of the base {base}: {response.status_code} {response.text}"
            raise WorkflowLoadError(msg)
        return str(response.json()["token"])

    return token
