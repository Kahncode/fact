"""
What a run's GitHub token may do (`docs/spec/09-runners-and-harnesses.md`, `docker`: Tokens; `19-cloud.md`).

A runner asks the API for a token narrowed to its run's repositories (`POST /api/v1/runner/runs/{id}/github-token`):
`read` for every command (clone, fetch, LFS downloads, agent sessions), `write` for the push alone, with `workflows`
too since GitHub refuses an App's push touching `.github/workflows/` without it. A project run's control activities ask
for `control` (pull requests, issues and comments, reading checks, statuses and Actions logs) and, to merge a PR,
`merge`, which adds `contents: write` (and `workflows`, for a PR touching `.github/workflows/`).
"""

from typing import Literal

type Access = Literal["read", "write", "control", "merge"]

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
}
CONTROL_ACCESS = frozenset({"control", "merge"})  # a control activity's: also for the bookkeeping after the run ends
