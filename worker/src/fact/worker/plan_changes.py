"""
What a planning session's work branch changes against the default branch: each file with its diff (`outputs.changes`).

Every planning checkpoint that pushes the work branch records them on its `checkpoint` step, the source of the planning
view's Spec tab (`docs/spec/11-ui-and-notifications.md`, Planning view). The diff of each file is taken from the merge
base (`origin/<default>...HEAD`), so what the default branch gained meanwhile never shows as the session's change.
"""

from fact.core.payload_text import cut_text
from fact.worker.workspace_git import WorkspaceGit

FILE_DIFF_MAX_BYTES = 50_000  # one file's diff kept on the checkpoint step, cut with a notice past it
DIFF_MAX_BYTES = 200_000  # all the files' diffs of one checkpoint step together; past it, only the paths


async def work_changes(git: WorkspaceGit, repo: str, default_branch: str) -> list[dict[str, str]]:
    """
    Return each file HEAD changes against `origin/<default branch>`: repository, path, status (`A`, `M`, `D`) and diff.

    Nothing when git cannot say (the push it follows went on regardless).
    """
    base = f"refs/remotes/origin/{default_branch}...HEAD"
    code, lines = await git("diff", "--no-renames", "--name-status", base)
    if code != 0:
        return []
    changes: list[dict[str, str]] = []
    budget = DIFF_MAX_BYTES
    for line in lines:
        status, _, path = line.partition("\t")
        if not path:
            continue
        if budget > 0:
            code, diff_lines = await git("diff", "--no-color", "--no-renames", base, "--", path)
            diff = cut_text("\n".join(diff_lines), min(FILE_DIFF_MAX_BYTES, budget)) if code == 0 else ""
            budget -= len(diff.encode())
        else:
            diff = f"(the diff of {path} is left out: the diffs of this checkpoint passed {DIFF_MAX_BYTES} bytes)"
        changes.append({"repo": repo, "path": path, "status": status.strip()[:1], "diff": diff})
    return changes
