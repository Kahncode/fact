"""
The repository setup checklist (`docs/spec/12-integrations.md`, Repository setup): advice only, never a gate.

fact holds no `Administration` permission and changes no repository setting (`16-decisions.md`, fact is never an admin
on a repository). Each check here is a function from what the App read of one repository (`RepositoryReads`, read by
`fact.core.github.setup_reads`) to a `SetupCheck`: `passed`, `advice` (what to change, with the GitHub page to change
it on) or `unknown` (the App could not read it; the same page). None is failed, and none blocks a run.

Free of I/O: the API's `GET /projects/{project}/repository-setup` and onboarding's `setup` stage build the same list.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from fact.core.github.labels import FACT_LABELS, differs
from pydantic import BaseModel, ConfigDict, Field

GITHUB = "https://github.com"
BRANCH_RULES_TITLE = "Default branch rules"
NEEDED = {"contents": "write", "pull_requests": "write"}  # push the task branch, open and merge its PRs
NEEDED_ON_TASKS = {"issues": "write"}  # label, comment and close the tasks
# GitHub's switch for each merge method (`ChangeSet(merge_method=...)`), and its name on the settings page
ALLOWED = {
    "squash": ("allow_squash_merge", "Allow squash merging"),
    "merge": ("allow_merge_commit", "Allow merge commits"),
    "rebase": ("allow_rebase_merge", "Allow rebase merging"),
}
# a CI workflow that runs fact's `.fact/` check: the composite action, or the check's command itself
FACT_CHECK_USE = re.compile(r"fact/\.github/actions/check|fact-check|fact\.sdk\.check", re.IGNORECASE)


class SetupStatus(StrEnum):
    PASSED = "passed"
    ADVICE = "advice"  # a setting a person may want to change, named in the message
    UNKNOWN = "unknown"  # the App could not read it with its permissions


class SetupCheckId(StrEnum):
    ACCESS = "access"
    MERGE = "merge"
    DELETE_BRANCH = "delete_branch"
    LABELS = "labels"
    FACT_CHECK = "fact_check"
    BRANCH_RULES = "branch_rules"
    SECRET_SCANNING = "secret_scanning"  # noqa: S105  # pragma: allowlist secret (a check id)


class SetupCheck(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: SetupCheckId
    title: str
    status: SetupStatus
    message: str
    link: str  # the GitHub page to look at or change it on


class RepositorySetup(BaseModel):
    """One repository's checklist: every check, in `CHECKS` order."""

    full_name: str
    home: bool = False
    task_repository: bool = False
    checks: list[SetupCheck] = Field(default_factory=list)


class MergePolicy(BaseModel):
    """What the project's workflows' `ChangeSet` steps ask of GitHub: their merge methods, and whether one auto-merges."""

    model_config = ConfigDict(frozen=True)

    merge_methods: list[str] = Field(default_factory=lambda: ["squash"])  # `ChangeSet`'s default
    auto_merge: bool = True  # `ChangeSet`'s default


@dataclass(frozen=True)
class Read:
    """One GitHub read: its value, or why the App could not read it (`missing`: GitHub answered 404)."""

    value: Any = None
    error: str | None = None
    missing: bool = False


@dataclass(frozen=True)
class RepositoryReads:
    """What the App read of one repository for its checklist; a read a check does not need on it is left empty."""

    full_name: str
    home: bool = False
    task_repository: bool = False
    permissions: Read = field(default_factory=Read)  # what the installation granted on it
    repo: Read = field(default_factory=Read)  # `GET /repos/{owner}/{repo}`
    labels: Read = field(default_factory=Read)  # the task repository's labels, keyed by lower-cased name
    workflows: Read = field(default_factory=Read)  # the home's CI workflow files, as text
    rules: Read = field(default_factory=Read)  # the rules on the default branch (`rules/branches/{branch}`)
    branch: Read = field(default_factory=Read)  # the default branch (`branches/{branch}`): `protected`

    def page(self, path: str = "") -> str:
        return f"{GITHUB}/{self.full_name}{path}"

    @property
    def default_branch(self) -> str:
        return str((self.repo.value or {}).get("default_branch") or "the default branch")


def _check(check: SetupCheckId, title: str, link: str) -> Callable[[SetupStatus, str], SetupCheck]:
    return lambda status, message: SetupCheck(id=check, title=title, status=status, message=message, link=link)


def _unreadable(read: Read) -> str:
    return f"The GitHub App could not read it: {read.error}"


def access(reads: RepositoryReads, policy: MergePolicy) -> SetupCheck:  # noqa: ARG001 - every check's shape
    """Check the App reaches the repository with the permissions fact needs."""
    out = _check(SetupCheckId.ACCESS, "GitHub App access", reads.page("/settings/installations"))
    if reads.permissions.missing:
        return out(SetupStatus.ADVICE, f"The GitHub App is not installed on {reads.full_name}: install it there.")
    if reads.permissions.error:
        return out(SetupStatus.UNKNOWN, _unreadable(reads.permissions))
    needed = NEEDED | (NEEDED_ON_TASKS if reads.task_repository else {})
    granted: Mapping[str, str] = reads.permissions.value or {}
    if lacking := [f"{name}: {level}" for name, level in needed.items() if granted.get(name) != level]:
        message = f"The GitHub App lacks {', '.join(lacking)} here: accept its permissions on the installation page."
        return out(SetupStatus.ADVICE, message)
    return out(SetupStatus.PASSED, f"The GitHub App reaches {reads.full_name} with {', '.join(needed)} write.")


def merge(reads: RepositoryReads, policy: MergePolicy) -> SetupCheck:
    """Check the workflows' merge methods are allowed, and auto-merge too when a `ChangeSet` has `auto_merge` on."""
    out = _check(SetupCheckId.MERGE, "Merge method and auto-merge", reads.page("/settings"))
    if reads.repo.error:
        return out(SetupStatus.UNKNOWN, _unreadable(reads.repo))
    switches = [ALLOWED[m] for m in dict.fromkeys(policy.merge_methods) if m in ALLOWED]
    if policy.auto_merge:
        switches.append(("allow_auto_merge", "Allow auto-merge"))
    if not switches:
        return out(SetupStatus.PASSED, "fact's workflows merge nothing on GitHub: no merge setting is needed.")
    repo: Mapping[str, Any] = reads.repo.value or {}
    if off := [name for key, name in switches if repo.get(key) is False]:
        message = f"Turn on {' and '.join(off)}: fact's workflows merge this way, and GitHub refuses it here."
        return out(SetupStatus.ADVICE, message)
    if unread := [name for key, name in switches if repo.get(key) is None]:
        return out(SetupStatus.UNKNOWN, f"GitHub did not tell the App whether {' and '.join(unread)} is on.")
    return out(SetupStatus.PASSED, f"{' and '.join(name for _, name in switches)}: on, as fact's workflows need.")


def delete_branch(reads: RepositoryReads, policy: MergePolicy) -> SetupCheck:  # noqa: ARG001 - every check's shape
    """Check head branches are deleted on merge (hygiene)."""
    out = _check(SetupCheckId.DELETE_BRANCH, "Delete head branches", reads.page("/settings"))
    if reads.repo.error:
        return out(SetupStatus.UNKNOWN, _unreadable(reads.repo))
    on = (reads.repo.value or {}).get("delete_branch_on_merge")
    if on is None:
        return out(SetupStatus.UNKNOWN, "GitHub did not tell the App whether head branches are deleted on merge.")
    if not on:
        message = "Turn on Automatically delete head branches: each merged task branch stays behind otherwise."
        return out(SetupStatus.ADVICE, message)
    return out(SetupStatus.PASSED, "Head branches are deleted once merged.")


def labels(reads: RepositoryReads, policy: MergePolicy) -> SetupCheck:  # noqa: ARG001 - every check's shape
    """Check fact's labels exist on the task repository (Sync labels makes them)."""
    out = _check(SetupCheckId.LABELS, "fact's labels", reads.page("/labels"))
    if not reads.task_repository:
        return out(SetupStatus.PASSED, "Not the task repository: fact labels issues on the task repository only.")
    if reads.labels.error:
        return out(SetupStatus.UNKNOWN, _unreadable(reads.labels))
    existing: Mapping[str, dict] = reads.labels.value or {}
    missing = [label.name for label in FACT_LABELS if label.name.lower() not in existing]
    drifted = [label.name for label in FACT_LABELS if (e := existing.get(label.name.lower())) and differs(label, e)]
    if missing or drifted:
        parts = [f"{len(missing)} missing" if missing else "", f"{len(drifted)} out of date" if drifted else ""]
        found = " and ".join(p for p in parts if p)
        message = (
            f"Of fact's {len(FACT_LABELS)} labels, {found} ({', '.join(missing + drifted)}): Sync labels fixes it."
        )
        return out(SetupStatus.ADVICE, message)
    return out(SetupStatus.PASSED, f"All {len(FACT_LABELS)} of fact's labels are there.")


def fact_check(reads: RepositoryReads, policy: MergePolicy) -> SetupCheck:  # noqa: ARG001 - every check's shape
    """Check CI runs fact's `.fact/` check (`.github/actions/check`) on the home repository."""
    out = _check(SetupCheckId.FACT_CHECK, "CI checks .fact/", reads.page("/actions"))
    if not reads.home:
        return out(SetupStatus.PASSED, "Not the home repository: .fact/ lives on the home repository only.")
    advice = "so a change that breaks .fact/ fails on its PR, before fact loads it."
    if reads.workflows.missing:
        return out(SetupStatus.ADVICE, f"No CI workflow: add one that runs fact's .github/actions/check, {advice}")
    if reads.workflows.error:
        return out(SetupStatus.UNKNOWN, _unreadable(reads.workflows))
    texts: Sequence[str] = reads.workflows.value or []
    if any(FACT_CHECK_USE.search(text) for text in texts):
        return out(SetupStatus.PASSED, "CI runs fact's .fact/ check.")
    return out(SetupStatus.ADVICE, f"No CI workflow runs fact's .github/actions/check: add it, {advice}")


RECOMMENDED_RULESET = (
    "add a ruleset requiring a pull request and the required CI check, with only the repository's admins exempt, so no"
    " installation token, a run's sandbox's included, can push the default branch."
)


def _holds(rules: Sequence[Mapping[str, Any]]) -> list[str]:
    """Name the rules that would make a merge by fact[bot] wait for a person."""
    found: list[str] = []
    for rule in rules:
        name, parameters = rule.get("type"), rule.get("parameters") or {}
        if name == "pull_request" and (count := parameters.get("required_approving_review_count") or 0):
            found.append(f"requires {count} approving review{'s' if count > 1 else ''}")
        if name == "pull_request" and parameters.get("require_code_owner_review"):
            found.append("requires a code owner's review")
        if name == "required_signatures":
            found.append("requires signed commits")
        if name == "merge_queue":
            found.append("merges through a merge queue")
    return found


def _unclear(reads: RepositoryReads) -> SetupCheck | None:
    """Return `unknown` when the App cannot tell whether a rule holds fact's merges, else None."""
    branch = reads.default_branch
    if (reads.branch.value or {}).get("protected") is True:
        message = (
            f"{branch} has branch protection, whose required reviews the App cannot read: check fact[bot] may merge."
        )
        out = _check(SetupCheckId.BRANCH_RULES, BRANCH_RULES_TITLE, reads.page("/settings/branches"))
        return out(SetupStatus.UNKNOWN, message)
    if reads.rules.error:
        out = _check(SetupCheckId.BRANCH_RULES, BRANCH_RULES_TITLE, reads.page("/settings/rules"))
        return out(SetupStatus.UNKNOWN, _unreadable(reads.rules))
    return None


def branch_rules(reads: RepositoryReads, policy: MergePolicy) -> SetupCheck:
    """
    Read the default branch's rules, as information.

    Advice for none at all (`RECOMMENDED_RULESET`), and for one fact[bot] cannot satisfy on auto-merge.
    """
    out = _check(SetupCheckId.BRANCH_RULES, BRANCH_RULES_TITLE, reads.page("/settings/rules"))
    branch = reads.default_branch
    if reads.rules.error and reads.branch.error:
        return out(SetupStatus.UNKNOWN, _unreadable(reads.rules))
    rules: Sequence[Mapping[str, Any]] = reads.rules.value or []
    protected = (reads.branch.value or {}).get("protected") is True
    if not rules and not protected and not reads.rules.error:
        return out(SetupStatus.ADVICE, f"No ruleset on {branch}: {RECOMMENDED_RULESET}")
    holds = _holds(rules)
    if not policy.auto_merge:
        found = f"{branch} {', '.join(holds)}" if holds else f"{branch} has rules"
        return out(SetupStatus.PASSED, f"{found}; fact's workflows leave merging to a person, so nothing waits.")
    if holds:
        message = (
            f"{branch} {', '.join(holds)}: with auto-merge on, fact's merges would wait for a person."
            " Let fact[bot] bypass the rule, or turn auto_merge off."
        )
        return out(SetupStatus.ADVICE, message)
    return _unclear(reads) or out(
        SetupStatus.PASSED, f"{branch} has rules fact[bot] can satisfy (required checks pass on their own)."
    )


def secret_scanning(reads: RepositoryReads, policy: MergePolicy) -> SetupCheck:  # noqa: ARG001 - every check's shape
    """
    Check secret scanning and its push protection are on (`security_and_analysis`).

    GitHub then refuses a push carrying a known token: a second guard behind fact's own check of each push.
    """
    out = _check(SetupCheckId.SECRET_SCANNING, "Secret scanning", reads.page("/settings/security_analysis"))
    if reads.repo.error:
        return out(SetupStatus.UNKNOWN, _unreadable(reads.repo))
    analysis: Mapping[str, Any] | None = (reads.repo.value or {}).get("security_and_analysis")
    if not analysis:
        message = "GitHub did not tell the App whether secret scanning and push protection are on: check them."
        return out(SetupStatus.UNKNOWN, message)
    switches = {  # GitHub's names in `security_and_analysis`, and on the settings page
        "secret_scanning": "Secret scanning",  # pragma: allowlist secret (a setting's name)
        "secret_scanning_push_protection": "Push protection",  # pragma: allowlist secret (a setting's name)
    }
    if off := [name for key, name in switches.items() if (analysis.get(key) or {}).get("status") != "enabled"]:
        message = (
            f"Turn on {' and '.join(off)}: GitHub then refuses a push carrying a known token,"
            " a second guard behind fact's own check of each push."
        )
        return out(SetupStatus.ADVICE, message)
    return out(
        SetupStatus.PASSED, "Secret scanning and push protection are on: GitHub refuses a push carrying a token."
    )


CHECKS: tuple[Callable[[RepositoryReads, MergePolicy], SetupCheck], ...] = (
    access,
    merge,
    delete_branch,
    labels,
    fact_check,
    branch_rules,
    secret_scanning,
)


def checklist(reads: RepositoryReads, policy: MergePolicy) -> RepositorySetup:
    """Run every check on what the App read of one repository."""
    return RepositorySetup(
        full_name=reads.full_name,
        home=reads.home,
        task_repository=reads.task_repository,
        checks=[check(reads, policy) for check in CHECKS],
    )
