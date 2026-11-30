"""
What a runner's GitHub token may do (`docs/spec/09-runners-and-harnesses.md`, `docker`: Tokens).

A runner asks the API for a token narrowed to its run's repositories (`POST /api/v1/runner/runs/{id}/github-token`):
`read` for every command (clone, fetch, LFS downloads, agent sessions), `write` for the push alone, with `workflows`
too since GitHub refuses an App's push touching `.github/workflows/` without it.
"""

from typing import Literal

type Access = Literal["read", "write"]

PERMISSIONS: dict[str, dict[str, str]] = {
    "read": {"contents": "read"},
    "write": {"contents": "write", "workflows": "write"},
}
