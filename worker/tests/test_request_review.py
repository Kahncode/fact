"""`request_review` against a mocked GitHub API: who the first request asks, and a login GitHub refuses."""

import json
from dataclasses import dataclass, field

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fact.core.github import GitHubApp
from fact.core.review_inputs import RequestReviewInput
from fact.core.types import PRRef
from fact.worker.activities.conversation import ConversationActivities
from temporalio.testing import ActivityEnvironment

REPO = "acme/widget"
KEY = f"gh:{REPO}#5"
PR = PRRef(repo=REPO, number=7, url=f"https://github.com/{REPO}/pull/7", head_sha="abc")


@dataclass
class FakeGitHub:
    assignees: list[str] | None = field(default_factory=list)  # None: the issue cannot be read
    owner_type: str = "User"
    merged: bool = False
    refused: str = ""  # the login a review request is refused for
    asked: list[str] = field(default_factory=list)

    def handle(self, request: httpx.Request) -> httpx.Response:  # noqa: PLR0911 - one answer per endpoint
        path = request.url.path
        if path.endswith("/installation"):
            return httpx.Response(200, json={"id": 7, "account": {"login": "acme"}})
        if path.endswith("/access_tokens"):
            return httpx.Response(201, json={"token": "ghs_fake", "expires_at": "2099-01-01T00:00:00Z"})
        if path == f"/repos/{REPO}/issues/5":
            if self.assignees is None:
                return httpx.Response(403, json={"message": "nope"})
            return httpx.Response(200, json={"assignees": [{"login": a} for a in self.assignees]})
        if path == f"/repos/{REPO}/pulls/7":
            return httpx.Response(200, json={"merged": self.merged})
        if path == f"/repos/{REPO}":
            return httpx.Response(200, json={"owner": {"login": "acme", "type": self.owner_type}})
        assert path == f"/repos/{REPO}/pulls/7/requested_reviewers"
        logins = json.loads(request.content)["reviewers"]
        if self.refused in logins:
            return httpx.Response(422, json={"message": "Reviews may only be requested from collaborators"})
        self.asked += logins
        return httpx.Response(201, json={})


@pytest.fixture(scope="module")
def private_key() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()


async def _request(fake: FakeGitHub, private_key: str, reviewers: list[str], task_key: str | None = KEY) -> list[str]:
    github = GitHubApp(1, private_key, api_url="https://gh.test", transport=httpx.MockTransport(fake.handle))
    spec = RequestReviewInput(run_id="r", pr=PR, reviewers=reviewers, task_key=task_key)
    await ActivityEnvironment().run(ConversationActivities(github).request_review, spec)
    return fake.asked


@pytest.mark.parametrize(
    ("fake", "reviewers", "asked"),
    [
        (FakeGitHub(assignees=["ann", "bob"]), ["lead"], ["ann", "bob"]),
        (FakeGitHub(), ["lead"], ["lead"]),
        (FakeGitHub(), [], ["acme"]),
        (FakeGitHub(owner_type="Organization"), [], []),
        (FakeGitHub(assignees=None), ["lead"], ["lead"]),
        (FakeGitHub(assignees=["ann"], merged=True), [], []),
    ],
    ids=["assignees", "reviewers", "user-owner", "organization", "unreadable-task", "merged"],
)
async def test_the_first_request_asks_the_first_that_names_someone(
    fake: FakeGitHub, reviewers: list[str], asked: list[str], private_key: str
) -> None:
    fake.asked = []
    assert await _request(fake, private_key, reviewers) == asked


async def test_a_refused_login_keeps_no_other_from_being_asked(private_key: str) -> None:
    fake = FakeGitHub(refused="outsider")
    assert await _request(fake, private_key, ["outsider", "lead"]) == ["lead"]


async def test_asking_again_asks_the_given_logins_alone(private_key: str) -> None:
    fake = FakeGitHub(assignees=["ann"])
    assert await _request(fake, private_key, ["octo"], task_key=None) == ["octo"]
