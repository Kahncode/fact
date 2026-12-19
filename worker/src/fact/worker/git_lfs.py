"""
The LFS objects a push sends: those the pointers of its new commits name, read with git alone, before git-lfs runs.

`git lfs push <url> <branch>` cannot tell what the remote has when it is given a URL rather than a remote's name (fact
names the URL, `fact.worker.git_push`), so it goes through every LFS object of the branch's history on each push. fact
reads instead the objects the pushed commits add (`pushed_range`: past `origin`'s remote-tracking branches), those of
earlier unpushed commits included, and hands git-lfs exactly those (`git lfs push --object-id <url> <oid>...`); none,
and git-lfs never runs.

Three git commands, whatever the history's size: `rev-list --objects` lists the objects the range adds, blobs under
1024 bytes alone (a pointer is smaller, as git-lfs reads it), `cat-file --batch-check` keeps the blobs, and
`cat-file --batch` prints them, each a pointer when it starts with the spec's `version` line and names an
`oid sha256:<hex>`. It runs no filter or attribute of the clone's, so `.gitattributes` changes nothing it finds.
"""

import re
from collections.abc import Callable

from fact.worker.push_check import pushed_range
from fact.worker.workspace_git import WorkspaceGit

POINTER_MAX = 1024  # bytes: a larger blob is never a pointer (git-lfs's own cut-off)
POINTER_VERSIONS = frozenset(
    {"version https://git-lfs.github.com/spec/v1", "version https://hawser.github.com/spec/v1"}
)  # the first line of a pointer, as git-lfs reads it (the second is its pre-1.0 spec's)
OID = re.compile(r"^oid sha256:([0-9a-f]{64})$")
BATCH = 100  # object ids per `git lfs push --object-id`, keeping its command line short


class LfsError(RuntimeError):
    """Reading the pushed commits' objects, or uploading them, failed: the branch is not pushed."""


async def _batch(git: WorkspaceGit, option: str, objects: list[str]) -> list[str]:
    """Return the lines `git cat-file <option>` prints for `objects`, given on its standard input."""
    code, lines = await git("cat-file", option, stdin="".join(f"{sha}\n" for sha in objects))
    if code != 0:
        msg = f"git cat-file {option} failed ({code}): {' '.join(lines)[-1000:]}"
        raise LfsError(msg)
    return lines


def pointer_oids(lines: list[str], blobs: list[str]) -> list[str]:
    """
    Return the LFS objects named by the pointers among `blobs`, from what `git cat-file --batch` printed for them.

    A blob's content is the lines between its header (`<sha> blob <size>`) and the next one's: `blobs` says which
    header lines are git's, so no content line is taken for one.
    """
    headers = {f"{sha} blob" for sha in blobs}
    contents: list[list[str]] = []
    for line in lines:
        if line.rpartition(" ")[0] in headers:
            contents.append([])
        elif contents:
            contents[-1].append(line.strip())
    found: set[str] = set()
    for content in contents:
        if content and content[0] in POINTER_VERSIONS:
            found.update(match[1] for text in content[1:] if (match := OID.match(text)) is not None)
    return sorted(found)


async def pushed_objects(git: WorkspaceGit, revisions: list[str]) -> list[str]:
    """Return the LFS objects (sha256 oids) named by pointers the commits of `revisions` add, sorted; `LfsError`."""
    code, lines = await git("rev-list", "--objects", f"--filter=blob:limit={POINTER_MAX}", *revisions)
    if code != 0:
        msg = f"git rev-list failed ({code}): {' '.join(lines)[-1000:]}"
        raise LfsError(msg)
    objects = [line.split()[0] for line in lines if line.strip()]
    if not objects:
        return []
    checked = await _batch(git, "--batch-check=%(objecttype) %(objectname)", objects)
    blobs = [fields[1] for line in checked if len(fields := line.split()) == 2 and fields[0] == "blob"]  # noqa: PLR2004
    if not blobs:
        return []
    return pointer_oids(await _batch(git, "--batch", blobs), blobs)


async def has_lfs(git: WorkspaceGit) -> bool:
    """
    Whether `git lfs` runs where the clone is.

    Without it nothing was ever cleaned into LFS there, so a branch made there has no LFS object to upload.
    """
    return await git.ok("lfs", "version")


async def push_lfs(  # noqa: PLR0913 - the push's URL, environment and log
    git: WorkspaceGit,
    url: str,
    branch: str,
    *,
    env: dict[str, str],
    log: Callable[[str], None],
    redact: Callable[[str], str],
) -> None:
    """
    Upload the LFS objects the commits a push of `branch` sends add, to `url` with the push's `env`; none: nothing runs.

    Output lines go to `log`, through `redact`; a failure raises `LfsError`.
    """
    oids = await pushed_objects(git, pushed_range(branch))
    if not oids:
        log("the pushed commits add no LFS object")
        return
    if not await has_lfs(git):
        log(f"git-lfs is not installed here: the {len(oids)} LFS object(s) the pushed commits name are not uploaded")
        return
    log(f"the pushed commits add {len(oids)} LFS object(s)")
    for start in range(0, len(oids), BATCH):
        args = ["lfs", "push", "--object-id", url, *oids[start : start + BATCH]]
        log(f"$ git lfs push --object-id {url} ({len(args) - 4} object(s))")
        code, lines = await git(*args, env=env, redact=redact)
        for line in lines:
            log(line)
        if code != 0:
            msg = f"git lfs push failed ({code}): {' '.join(lines)[-1000:]}"
            raise LfsError(msg)
