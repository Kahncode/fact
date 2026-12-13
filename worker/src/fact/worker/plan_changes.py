"""
What a range of commits changes: each file with its status, lines added and removed, and diff.

Two readers. A planning session's work branch against the default branch (`work_changes`, `outputs.changes`): every
planning checkpoint that pushes the work branch records them on its `checkpoint` step, the source of the planning
view's Spec tab (`docs/spec/11-ui-and-notifications.md`, Planning view), each diff taken from the merge base
(`origin/<default>...HEAD`), so what the default branch gained meanwhile never shows as the session's change. And a
writing step's commits since its start (`fact.worker.step_changes`, its Files edited tab).
"""

from fact.core.payload_text import cut_text
from fact.worker.workspace_git import WorkspaceGit

FILE_DIFF_MAX_BYTES = 50_000  # one file's diff kept, cut with a notice past it
DIFF_MAX_BYTES = 200_000  # all the files' diffs of one list together; past it, only the paths and counts

type FileChange = dict[str, str | int]


def _count(value: str) -> int:
    """Return a count of `git diff --numstat`; a binary file's `-` counts 0."""
    return int(value) if value.isdigit() else 0


async def file_changes(git: WorkspaceGit, repo: str, revs: str) -> list[FileChange]:
    """
    Return each file `revs` (`A..B`, `A...B`) changes: repository, path, status (`A`, `M`, `D`), added, removed, diff.

    No rename detection, so a moved file is a deletion and an addition. Nothing when git cannot say.
    """
    code, lines = await git("diff", "--no-renames", "--name-status", revs)
    if code != 0:
        return []
    code, stats = await git("diff", "--no-renames", "--numstat", revs)
    counts: dict[str, tuple[int, int]] = {}
    for line in stats if code == 0 else []:
        added, removed, path = [*line.split("\t", 2), "", ""][:3]
        if path:
            counts[path] = (_count(added), _count(removed))
    changes: list[FileChange] = []
    budget = DIFF_MAX_BYTES
    for line in lines:
        status, _, path = line.partition("\t")
        if not path:
            continue
        if budget > 0:
            code, diff_lines = await git("diff", "--no-color", "--no-renames", revs, "--", path)
            diff = cut_text("\n".join(diff_lines), min(FILE_DIFF_MAX_BYTES, budget)) if code == 0 else ""
            budget -= len(diff.encode())
        else:
            diff = f"(the diff of {path} is left out: the diffs passed {DIFF_MAX_BYTES} bytes)"
        added, removed = counts.get(path, (0, 0))
        change: FileChange = {"repo": repo, "path": path, "status": status.strip()[:1]}
        changes.append(change | {"added": added, "removed": removed, "diff": diff})
    return changes


async def work_changes(git: WorkspaceGit, repo: str, default_branch: str) -> list[FileChange]:
    """Return each file HEAD changes against `origin/<default branch>`, from their merge base (`file_changes`)."""
    return await file_changes(git, repo, f"refs/remotes/origin/{default_branch}...HEAD")
