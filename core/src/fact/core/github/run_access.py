"""
What a run's GitHub token may do (`docs/spec/sandboxes.md`, `docker`: Tokens; `docs/spec/hosting.md`).

A runner asks the API for a token narrowed to its run's repositories (`POST /api/v1/runner/runs/{id}/github-token`):
`read` for every command (clone, fetch, LFS downloads, agent sessions), `write` for the push alone, with `workflows`
too since GitHub refuses an App's push touching `.github/workflows/` without it. A project run's control activities ask
for `control` (pull requests, issues and comments, reading checks, statuses and Actions logs) and, to merge a PR,
`merge`, which adds `contents: write` (and `workflows`, for a PR touching `.github/workflows/`). Re-running a PR's
failed Actions jobs (`rerun_ci`) asks for `rerun`, which adds `actions: write` for that call alone: an App without it
still gets every other access, and only the re-run is refused.
"""

from typing import Literal

type Access = Literal["read", "write", "control", "merge", "rerun"]

CONTROL = {
    "contents": "read",
    "pull_requests": "write",
    "issues": "write",
    "checks": "read",
    "statuses": "read",
    "actions": "read",
}
PERMISSIONS: dict[str, dict[str, str]] = {
    "read": {"contents": "read"},
    "write": {"contents": "write", "workflows": "write"},
    "control": CONTROL,
    "merge": CONTROL | {"contents": "write", "workflows": "write"},
    "rerun": CONTROL | {"actions": "write"},
}
CONTROL_ACCESS = frozenset({"control", "merge"})  # a control activity's: also for the bookkeeping after the run ends
