"""
What a writing step changed in git, whatever tool or command changed it: the source of its Files edited tab.

The end checkpoint of every `Agent` and `Script` step that writes (`CheckpointInput.changes`), after any `wip:` commit,
lists in each clone what the commits since the step's start head changed (`git diff <start>..HEAD`, `plan_changes`):
each file with its status, lines added and removed, and diff. The whole list goes to the artifact store as the step's
`changes.json` (`runs/<run>/<stage>/<attempt>/changes.json`, scrubbed whole like any artifact), never in a Temporal
payload nor on the step's row, which gets the counts alone (`StepChanges.summary`) and the artifact's key
(`changes_ref`). A step that changed nothing writes none. Best effort: git that cannot say, or an upload that fails,
records nothing and the checkpoint goes on.

`changes.json` is `{"files": [{repo, path, status, added, removed, diff}]}`, `path` relative to its repository.
"""

import json
import tempfile
from pathlib import Path

from fact.core.artifacts import step_key
from fact.core.git_inputs import CheckpointInput, StepChanges
from fact.core.logging import get_logger
from fact.worker.plan_changes import FileChange, file_changes
from fact.worker.reporting import StepReporter
from fact.worker.runners.base import Runner, RunnerError
from fact.worker.workspace_git import WorkspaceGit

log = get_logger(__name__)

CHANGES_NAME = "changes.json"


async def list_changes(runner: Runner, spec: CheckpointInput) -> list[FileChange]:
    """Each file the step's commits changed since its start, in every clone `spec.changes.since` names."""
    if spec.changes is None:
        return []
    files: list[FileChange] = []
    for repo in spec.repos:
        since = spec.changes.since.get(repo.full_name)
        worktree = spec.handle.repos.get(repo.full_name)
        if not since or worktree is None:
            continue
        git = WorkspaceGit(runner, spec.handle, worktree)
        try:
            files += await file_changes(git, repo.full_name, f"{since}..HEAD")
        except RunnerError as exc:
            log.warning("step_changes_unread", repo=repo.full_name, error=str(exc))
    return files


async def record_changes(runner: Runner, reporter: StepReporter, spec: CheckpointInput) -> StepChanges | None:
    """Upload what the step changed as its `changes.json` and return the counts; None when nothing (or not stored)."""
    if spec.changes is None:
        return None
    files = await list_changes(runner, spec)
    if not files:
        return None
    key = step_key(spec.run_id, spec.changes.stage_id, spec.changes.attempt, CHANGES_NAME)
    with tempfile.TemporaryDirectory(prefix="fact-changes-") as folder:
        path = Path(folder) / CHANGES_NAME
        path.write_text(json.dumps({"files": files}), encoding="utf-8")
        if not await reporter.upload(key, path):
            log.warning("step_changes_not_stored", key=key)
            return None
    return StepChanges(
        files_changed=len(files),
        lines_added=sum(int(f["added"]) for f in files),
        lines_removed=sum(int(f["removed"]) for f in files),
        ref=key,
    )
