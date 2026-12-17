"""
A project run's GitHub access as the control worker builds it (`fact.worker.run_scope`), against fakes.

`FakeApi` is the factory API: it issues the run's token, mints its GitHub tokens only for that run token (recording
each access asked), refuses a run token to any other project or workflow, and names the App's bot user. `run_scoped` returns the `RunScopedGitHub` the control activities
get (`for_merge` gives the merge's), its GitHub calls answered by the test's fake GitHub; `RUN` is the run they act for (`acting(RUN)`).
"""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx
from fact.worker.run_scope import ActingRun, RunScopedGitHub, RunTokens, run_http, scoped_github

API = "http://api.test"
RUN = ActingRun(run_id="r", workflow_id="wf-r", project="acme")
RUN_TOKEN = "fact_run_scoped_test"  # noqa: S105 - fake


@dataclass
class FakeApi:
    """The factory API's run-token and GitHub-token routes; `github_token` is what it mints."""

    github_token: str
    run_tokens: int = 0
    accesses: list[str] = field(default_factory=list)
    refused: frozenset[str] = frozenset()  # accesses refused (403), as for a permission the App lacks

    async def handle(self, request: httpx.Request) -> httpx.Response:
        expires = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
        path = request.url.path
        if path == f"/api/v1/runner/runs/{RUN.run_id}/run-token":
            self.run_tokens += 1
            if json.loads(request.content) != {"project": RUN.project, "workflow_id": RUN.workflow_id}:
                return httpx.Response(403, json={"detail": "not the run of that project and workflow"})
            return httpx.Response(200, json={"token": RUN_TOKEN, "expires_at": expires})
        if request.headers.get("Authorization") != f"Bearer {RUN_TOKEN}":
            return httpx.Response(401, json={"detail": "not the run's token"})
        if path == f"/api/v1/runner/runs/{RUN.run_id}/github-token":
            return self._github_token(json.loads(request.content)["access"], expires)
        if path == "/api/v1/runner/github-identity":
            return httpx.Response(200, json={"name": "fact[bot]", "email": "1+fact[bot]@users.noreply.github.com"})
        return httpx.Response(404)

    def _github_token(self, access: str, expires: str) -> httpx.Response:
        self.accesses.append(access)
        if access in self.refused:
            return httpx.Response(403, json={"detail": f"the GitHub App lacks a permission of {access} access"})
        return httpx.Response(200, json={"token": self.github_token, "expires_at": expires})


def run_scoped(api: FakeApi, github: httpx.MockTransport) -> RunScopedGitHub:
    """Return the run-scoped GitHub access of `RUN`, its tokens from `api`, its calls to `github`."""
    transport = httpx.MockTransport(api.handle)
    tokens = RunTokens(httpx.AsyncClient(transport=transport), API)
    issued = scoped_github(run_http(tokens, 5, transport=transport), API)
    return RunScopedGitHub(issued, api_url="https://gh.test", transport=github)
