"""
No file GitHub would refuse enters a commit fact makes (`docs/as-built/pushes.md`, Files too large for GitHub).

`unstage_large` takes out of the index every file whose content, as git stored it, is over `MAX_FILE_BYTES`: a file Git
LFS tracks is stored as its small pointer, so it stays whatever its size on disk. The files stay in the clone.
"""

from dataclasses import dataclass

from fact.worker.runners.base import RunnerError
from fact.worker.workspace_git import WorkspaceGit

MAX_FILE_BYTES = 100 * 1024 * 1024  # GitHub refuses a push holding a larger file, which it calls 100 MB
GITLINK = "160000"  # a submodule's entry: a commit, not a file
ABSENT = "000000"  # the new side of a deletion


@dataclass(frozen=True)
class LargeFile:
    """A file left out of a commit: its path in the clone and the size of what git would store."""

    path: str
    size: int


def left_out_warning(repository: str, files: list[LargeFile]) -> str:
    """Return the warning of a step that left `files` of `repository` out of its commit."""
    listed = ", ".join(f"`{file.path}` ({file.size / 1024**2:.1f} MB)" for file in files)
    return (
        f"warning: left out of the commit in {repository}, as GitHub refuses a file over 100 MB: {listed}."
        " It stays in the workspace only, and goes with it"
    )


async def unstage_large(git: WorkspaceGit) -> list[LargeFile]:
    """Unstage every staged file over `MAX_FILE_BYTES` and return them; `RunnerError` when git cannot say."""
    large: list[LargeFile] = []
    for sha, size in (await _large_blobs(git)).items():
        # `-z`, one blob at a time: a short output, and every path as it is, unquoted
        _, lines = await git(
            "diff", "--cached", "--name-only", "--no-renames", "--diff-filter=d", "-z", f"--find-object={sha}"
        )
        large += [LargeFile(path, size) for path in "\n".join(lines).split("\0") if path]
    if large:
        await git.lines("reset", "--quiet", "--", *(f":(top,literal){file.path}" for file in large))
    return sorted(large, key=lambda file: file.path)


async def _large_blobs(git: WorkspaceGit) -> dict[str, int]:
    """Return the staged blobs over `MAX_FILE_BYTES`, with their sizes."""
    staged = set()
    for line in await git.lines("diff", "--cached", "--raw", "--no-renames", "--no-abbrev"):
        _, mode, _, sha = line.split("\t", 1)[0].split()[:4]
        if mode not in {GITLINK, ABSENT}:
            staged.add(sha)
    if not staged:
        return {}
    code, lines = await git("cat-file", "--batch-check=%(objectname) %(objectsize)", stdin="\n".join(staged) + "\n")
    if code != 0:
        msg = f"git cat-file failed ({code}) in {git.worktree}: {' '.join(lines)[-500:]}"
        raise RunnerError(msg)
    sizes = (line.split() for line in lines if line.strip())
    return {sha: int(size) for sha, size in sizes if int(size) > MAX_FILE_BYTES}
