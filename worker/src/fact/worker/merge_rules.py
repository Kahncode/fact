"""
What the default branch's rules say a merge needs from CI (`docs/spec/change-sets.md`, CI).

They are judged the same by the wait for CI (`fact.worker.activities.ci`) and by every merge
(`fact.worker.activities.merge.not_green`, which the plan's commit uses too).

The rules are the default branch's rulesets and its classic branch protection, read with the App's metadata and
contents permissions. Only checks fact trusts decide whether CI is green (`docs/spec/security.md`, Security strategy):

- Where the rules require checks, those alone count. A required check not reported on the commit yet is pending
  (`missing`): GitHub blocks the merge until it does. Any other check is ignored: it holds nothing, starts no fix and
  does not stop a merge.
- Where they require none (rules asking only for a PR or a review included), GitHub Actions' check runs count; any
  other App's check or status is ignored, neither green nor red.

Rules the App may not read (403, 404) require nothing as far as fact can tell: GitHub Actions alone decides
(`MergeRules.readable` is False, and the caller says so in its log).
"""

from dataclasses import dataclass

import httpx
from fact.core.github import GitHubError, GitHubNotFoundError
from fact.core.github.checks import ACTIONS_APP, CICheck
from fact.core.github.pages import pages
from fact.core.repository_setup_reads import WORKFLOW_SUFFIXES, WORKFLOWS_DIR

EXPECTED = "expected"  # the status of a required check not reported yet, as GitHub shows it
UNREADABLE_RULES = frozenset({403, 404})  # the App may not read the rules or protection: GitHub Actions alone decides


@dataclass(frozen=True)
class RequiredCheck:
    """A check or status the default branch's rules require: its name, and the App it must come from (None: any)."""

    context: str
    app_id: int | None = None

    def matches(self, check: CICheck) -> bool:
        """
        Whether `check` is this required one. A commit status carries no App, so it matches only a rule naming none.
        """
        return check.name == self.context and (self.app_id is None or check.app_id == self.app_id)


def _ruleset_checks(rules: object) -> list[RequiredCheck]:
    """Return the required checks of the active rules on a branch (`rules/branches/{branch}`)."""
    required = [
        rule.get("parameters") or {}
        for rule in (rules if isinstance(rules, list) else [])
        if isinstance(rule, dict) and rule.get("type") == "required_status_checks"
    ]
    return [
        RequiredCheck(str(c.get("context", "")), c.get("integration_id"))
        for params in required
        for c in params.get("required_status_checks") or []
    ]


def _protection_checks(branch: object) -> list[RequiredCheck]:
    """Return the required checks of the branch's classic protection (`branches/{branch}`); an `app_id` of -1 is any App."""
    protection = (branch.get("protection") if isinstance(branch, dict) else None) or {}
    required = protection.get("required_status_checks") or {}
    if not protection.get("enabled") or required.get("enforcement_level") == "off":
        return []
    if checks := required.get("checks"):
        return [
            RequiredCheck(str(c.get("context", "")), c.get("app_id") if c.get("app_id", -1) != -1 else None)
            for c in checks
        ]
    return [RequiredCheck(str(c)) for c in required.get("contexts") or []]


async def required_checks(client: httpx.AsyncClient, full_name: str) -> list[RequiredCheck]:
    """Every check or status the default branch's rulesets and classic protection require."""
    repo = (await client.get(f"/repos/{full_name}")).json()
    branch = str(repo.get("default_branch") or "main")
    rules = await pages(client, f"/repos/{full_name}/rules/branches/{branch}")
    protection = (await client.get(f"/repos/{full_name}/branches/{branch}")).json()
    return [r for r in [*_ruleset_checks(rules), *_protection_checks(protection)] if r.context]


def missing(checks: list[CICheck], required: tuple[RequiredCheck, ...]) -> list[CICheck]:
    """Return a pending check for each required one no check on the commit matches yet, once per context."""
    names: dict[str, CICheck] = {}
    for r in required:
        if r.context not in names and not any(r.matches(c) for c in checks):
            names[r.context] = CICheck(name=r.context, status=EXPECTED, conclusion=None, url="")
    return list(names.values())


@dataclass(frozen=True)
class MergeRules:
    """The checks the default branch's rules require; `readable` is False when the App may not read them."""

    required: tuple[RequiredCheck, ...] = ()
    readable: bool = True

    @property
    def requires_checks(self) -> bool:
        """Whether the rules name checks, which then alone decide: CI is green at the first poll they all passed."""
        return bool(self.required)

    def counts(self, check: CICheck) -> bool:
        """Whether `check` decides CI: a required one where checks are required, else a GitHub Actions check run."""
        if self.required:
            return any(r.matches(check) for r in self.required)
        return check.app == ACTIONS_APP

    def counted(self, checks: list[CICheck]) -> list[CICheck]:
        """Return the checks that decide CI, with a pending one for each required check not reported yet."""
        return [*(c for c in checks if self.counts(c)), *missing(checks, self.required)]

    def ignored(self, checks: list[CICheck]) -> list[str]:
        """Name the checks on the commit that do not count, each once."""
        return sorted({c.name for c in checks if not self.counts(c)} - {c.name for c in checks if self.counts(c)})

    def blocking(self, checks: list[CICheck]) -> list[str]:
        """Name the counted checks that are not complete and passing: while any is, the merge must wait."""
        return [c.name for c in self.counted(checks) if not c.done or c.failed]


async def read_rules(client: httpx.AsyncClient, full_name: str) -> MergeRules:
    """
    Read what the default branch's rules require of CI.

    Rules the App may not read (404, or a 403 that is no rate limit) give `readable` False, requiring nothing. Any other
    error is raised, so a transient one is retried instead of counting only GitHub Actions.
    """
    try:
        return MergeRules(tuple(await required_checks(client, full_name)))
    except GitHubError as exc:
        if exc.status_code not in UNREADABLE_RULES or exc.rate_limited:
            raise
        return MergeRules(readable=False)


async def has_workflows(client: httpx.AsyncClient, full_name: str, ref: str) -> bool:
    """Whether the commit at `ref` has a workflow file GitHub Actions would run (`.github/workflows/*.yml`)."""
    try:
        listing = (await client.get(f"/repos/{full_name}/contents/{WORKFLOWS_DIR}", params={"ref": ref})).json()
    except GitHubNotFoundError:
        return False
    entries = listing if isinstance(listing, list) else []
    return any(
        isinstance(e, dict) and e.get("type") == "file" and str(e.get("name", "")).endswith(WORKFLOW_SUFFIXES)
        for e in entries
    )
