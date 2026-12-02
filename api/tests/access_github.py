"""
A fake GitHub for project access: each repository's visibility and each person's role on it, beside the issues.

`roles` holds GitHub's role names (`admin`, `maintain`, `write`, `triage`, `read`) and is served as GitHub's permission
endpoint answers: `permission` the base role (`maintain` reads as `write`, `triage` as `read`) and `role_name` the role.
A person with no role reads `read` on a public repository and `none` on a private one. `refuse` answers 403 on the
permission read, as when the App lacks it; `down` fails every call; `rate_remaining` is the core budget its access
answers say is left, until an hour from now. Everything else is the mirror tests' fake.
"""

import time
from dataclasses import dataclass, field

import httpx
from mirror_github import MirrorGitHub

BASE = {"admin": "admin", "maintain": "write", "write": "write", "triage": "read", "read": "read"}


@dataclass
class AccessGitHub(MirrorGitHub):
    private: dict[str, bool] = field(default_factory=dict)  # repository -> private
    roles: dict[tuple[str, str], str] = field(default_factory=dict)  # (repository, login) -> GitHub role
    refuse: bool = False
    down: bool = False
    rate_remaining: int | None = None

    def handle(self, request: httpx.Request) -> httpx.Response:
        parts = request.url.path.strip("/").split("/")
        repo = "/".join(parts[1:3])
        if self.down:
            response = httpx.Response(503, json={"message": "GitHub is down"})
        elif parts[0] == "repos" and len(parts) == len(["repos", "owner", "name"]):
            response = httpx.Response(200, json={"full_name": repo, "private": self.private.get(repo, False)})
        elif parts[3:4] == ["collaborators"] and parts[-1] == "permission":
            response = self._permission(repo, parts[4])
        else:
            return super().handle(request)
        if self.rate_remaining is not None:
            reset = str(int(time.time()) + 3600)
            response.headers.update({"X-RateLimit-Remaining": str(self.rate_remaining), "X-RateLimit-Reset": reset})
        self.requests.append((request.method, request.url.path, response.status_code))
        return response

    def _permission(self, repo: str, login: str) -> httpx.Response:
        if self.refuse:
            return httpx.Response(403, json={"message": "Resource not accessible by integration"})
        role = self.roles.get((repo, login))
        if role is None:
            permission = "none" if self.private.get(repo, False) else "read"
            return httpx.Response(200, json={"permission": permission, "role_name": permission, "user": None})
        return httpx.Response(200, json={"permission": BASE[role], "role_name": role, "user": {"login": login}})

    def home_reads(self) -> int:
        """How many repository reads (its visibility) were made so far."""
        return sum(1 for _, path, _ in self.requests if path.count("/") == len(["", "repos", "owner", "name"]) - 1)

    def permission_reads(self) -> int:
        """How many permission reads were made so far."""
        return sum(1 for _, path, _ in self.requests if path.endswith("/permission"))
