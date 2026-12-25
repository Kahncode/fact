"""
The pull requests of the task mirror's fake GitHub (`mirror_github`).

PRs are read one at a time (`GET /repos/{repo}/pulls/{n}`, from `pulls`: number -> `open`, `merged` or `closed`), and
a PATCH closes one; a branch's list of open PRs is always empty.
"""

import json
from dataclasses import dataclass, field

import httpx
from issues_env import MAINTAINER


@dataclass
class FakePulls:
    pulls: dict[int, str] = field(default_factory=dict)  # PR number -> `open`, `merged` or `closed`
    merged_by: dict[int, dict[str, str]] = field(default_factory=dict)  # PR number -> who merged it, else a person

    def _pulls(self, request: httpx.Request, parts: list[str]) -> httpx.Response:
        """Answer a branch's open PRs (none listed), or one PR, which a PATCH closes."""
        if len(parts) == 4:  # noqa: PLR2004 - `/repos/{owner}/{repo}/pulls`
            return httpx.Response(200, json=[])
        n = int(parts[4])
        if request.method == "PATCH" and n in self.pulls:
            self.pulls[n] = json.loads(request.content).get("state", self.pulls[n])
        return self._pull(n)

    def _pull(self, n: int) -> httpx.Response:
        if n not in self.pulls:
            return httpx.Response(404, json={"message": "Not Found"})
        merged = self.pulls[n] == "merged"
        state = "open" if self.pulls[n] == "open" else "closed"
        merged_by = self.merged_by.get(n, {"login": MAINTAINER, "type": "User"}) if merged else None
        return httpx.Response(200, json={"number": n, "state": state, "merged": merged, "merged_by": merged_by})
