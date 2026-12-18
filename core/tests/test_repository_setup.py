"""The repository setup checklist: each check's status from what the App read, and the reads themselves (GETs only)."""

import base64
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fact.core.github import FACT_LABELS, GitHubApp
from fact.core.github.setup_reads import repository_setup
from fact.core.repository_setup import access, branch_rules, checklist, merge, secret_scanning
from fact.core.repository_setup_models import MergePolicy, Read, RepositoryReads, SetupCheckId, SetupStatus

HOME = "acme/app"
OTHER = "acme/lib"
FULL_REPO = {
    "default_branch": "main",
    "allow_squash_merge": True,
    "allow_merge_commit": False,
    "allow_rebase_merge": True,
    "allow_auto_merge": True,
    "delete_branch_on_merge": True,
    "security_and_analysis": {
        "secret_scanning": {"status": "enabled"},
        "secret_scanning_push_protection": {"status": "enabled"},
    },
}
GRANTED = {"contents": "write", "pull_requests": "write", "issues": "write", "actions": "write", "metadata": "read"}
RECOMMENDED = [  # a PR and the required CI check: nothing fact[bot] cannot satisfy
    {"type": "pull_request", "parameters": {"required_approving_review_count": 0}},
    {"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "ci-ok"}]}},
]
CI = "jobs:\n  check:\n    steps:\n      - uses: Kahncode/fact/.github/actions/check@main\n"


def _reads(**changes: Any) -> RepositoryReads:  # noqa: ANN401 - any read
    """Read a home and task repository whole, every setting as fact wants it, but for `changes`."""
    labels = {
        label.name.lower(): {"name": label.name, "color": label.color, "description": label.description}
        for label in FACT_LABELS
    }
    base: dict[str, Any] = {
        "full_name": HOME,
        "home": True,
        "task_repository": True,
        "permissions": Read(value=GRANTED),
        "repo": Read(value=FULL_REPO),
        "labels": Read(value=labels),
        "workflows": Read(value=[CI]),
        "rules": Read(value=RECOMMENDED),
        "branch": Read(value={"protected": False}),
    }
    return RepositoryReads(**(base | changes))


def _status(setup: Any, check: SetupCheckId) -> SetupStatus:  # noqa: ANN401 - a RepositorySetup
    return next(c.status for c in setup.checks if c.id == check)


def test_a_repository_set_up_as_fact_wants_passes_every_check() -> None:
    setup = checklist(_reads(), MergePolicy())
    assert [c.id for c in setup.checks] == list(SetupCheckId)
    assert {c.status for c in setup.checks} == {SetupStatus.PASSED}
    assert all(c.link.startswith(f"https://github.com/{HOME}/") for c in setup.checks)


def test_a_default_branch_without_a_ruleset_is_advised_the_recommended_one() -> None:
    check = branch_rules(_reads(rules=Read(value=[]), branch=Read(value={"protected": False})), MergePolicy())
    assert check.status is SetupStatus.ADVICE
    assert "requiring a pull request and the required CI check" in check.message
    assert "admins exempt" in check.message


@pytest.mark.parametrize(
    ("policy", "repo", "named"),
    [
        (MergePolicy(merge_methods=["merge"], auto_merge=False), FULL_REPO, "Allow merge commits"),
        (MergePolicy(), FULL_REPO | {"allow_auto_merge": False}, "Allow auto-merge"),
    ],
)
def test_a_merge_setting_github_refuses_is_advice_naming_it(policy: MergePolicy, repo: dict, named: str) -> None:
    check = merge(_reads(repo=Read(value=repo)), policy)
    assert check.status is SetupStatus.ADVICE
    assert named in check.message


def test_auto_merge_off_on_github_is_fine_when_no_workflow_auto_merges() -> None:
    check = merge(_reads(repo=Read(value=FULL_REPO | {"allow_auto_merge": False})), MergePolicy(auto_merge=False))
    assert check.status is SetupStatus.PASSED


def test_a_required_approval_is_advice_only_with_auto_merge_on() -> None:
    rules = Read(value=[{"type": "pull_request", "parameters": {"required_approving_review_count": 1}}])
    assert branch_rules(_reads(rules=rules), MergePolicy()).status is SetupStatus.ADVICE
    assert branch_rules(_reads(rules=rules), MergePolicy(auto_merge=False)).status is SetupStatus.PASSED


@pytest.mark.parametrize(
    ("analysis", "status"),
    [
        (FULL_REPO["security_and_analysis"] | {"secret_scanning_push_protection": {"status": "disabled"}}, "advice"),
        ({"secret_scanning": {"status": "disabled"}}, "advice"),
        (None, "unknown"),
    ],
)
def test_secret_scanning_without_push_protection_is_advice_and_unread_is_unknown(
    analysis: dict | None, status: str
) -> None:
    check = secret_scanning(_reads(repo=Read(value=FULL_REPO | {"security_and_analysis": analysis})), MergePolicy())
    assert check.status == status
    assert check.link == f"https://github.com/{HOME}/settings/security_analysis"


def test_what_the_app_cannot_read_is_unknown_never_failed() -> None:
    refused = Read(error="403 Forbidden")
    setup = checklist(
        _reads(permissions=refused, repo=refused, labels=refused, workflows=refused, rules=refused, branch=refused),
        MergePolicy(),
    )
    assert {c.status for c in setup.checks} == {SetupStatus.UNKNOWN}
    assert all(c.link for c in setup.checks)


def test_an_app_without_actions_write_is_advised_it_to_re_run_ci() -> None:
    check = access(_reads(permissions=Read(value=GRANTED | {"actions": "read"})), MergePolicy())
    assert check.status is SetupStatus.ADVICE
    assert "actions: write" in check.message


def test_missing_labels_and_no_ci_check_are_advice_on_the_home() -> None:
    setup = checklist(_reads(labels=Read(value={}), workflows=Read(missing=True, error="none")), MergePolicy())
    assert _status(setup, SetupCheckId.LABELS) is SetupStatus.ADVICE
    assert _status(setup, SetupCheckId.FACT_CHECK) is SetupStatus.ADVICE


@dataclass
class FakeGitHub:
    """GitHub as the App reads it: `HOME` installed and set up, `OTHER` not installed; every request is kept."""

    requests: list[httpx.Request] = field(default_factory=list)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == f"/repos/{OTHER}/installation":
            return httpx.Response(404, json={"message": "Not Found"})
        if path.endswith("/installation"):
            return httpx.Response(200, json={"id": 7, "account": {"login": "acme"}})
        if path == "/app":
            return httpx.Response(200, json={"id": 1, "slug": "fact-app", "name": "fact"})
        if path == "/app/installations/7/access_tokens":
            body = {"token": "ghs_x", "expires_at": "2099-01-01T00:00:00+00:00", "permissions": GRANTED}
            return httpx.Response(201, json=body)
        answers = {
            f"/repos/{HOME}": FULL_REPO,
            f"/repos/{HOME}/labels": [],
            f"/repos/{HOME}/contents/.github/workflows": [{"name": "ci.yml", "type": "file"}],
            f"/repos/{HOME}/contents/.github/workflows/ci.yml": {"content": base64.b64encode(CI.encode()).decode()},
            f"/repos/{HOME}/rules/branches/main": [],
            f"/repos/{HOME}/branches/main": {"protected": False},
        }
        if path in answers:
            return httpx.Response(200, json=answers[path])
        return httpx.Response(404, json={"message": "Not Found"})


def _key() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return pem.decode()


async def test_the_reads_only_get_besides_minting_the_token_and_cover_each_repository() -> None:
    github = FakeGitHub()
    app = GitHubApp(1, _key(), api_url="https://gh.test", transport=httpx.MockTransport(github.handle))
    setups = await repository_setup(app, [HOME, OTHER], home=HOME, task_repository=HOME, policy=MergePolicy())
    assert [s.full_name for s in setups] == [HOME, OTHER]
    assert _status(setups[0], SetupCheckId.LABELS) is SetupStatus.ADVICE  # no label on it yet
    assert _status(setups[1], SetupCheckId.ACCESS) is SetupStatus.ADVICE  # not installed
    links = {s.full_name: next(c.link for c in s.checks if c.id == SetupCheckId.ACCESS) for s in setups}
    assert links == {  # installing has a way back; accepting permissions happens on the installation page
        HOME: f"https://github.com/{HOME}/settings/installations",
        OTHER: "https://github.com/apps/fact-app/installations/new",
    }
    writes = [r for r in github.requests if r.method != "GET"]
    assert {(r.method, r.url.path) for r in writes} == {("POST", "/app/installations/7/access_tokens")}


async def test_without_the_app_every_check_is_unknown_saying_why() -> None:
    setups = await repository_setup(
        "the GitHub App is not configured", [HOME], home=HOME, task_repository=None, policy=MergePolicy()
    )
    unknown = [c for c in setups[0].checks if c.status is SetupStatus.UNKNOWN]
    assert unknown
    assert all("not configured" in c.message for c in unknown)
