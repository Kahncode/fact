"""
What the repository setup checklist (`fact.core.repository_setup`) reads, and what it answers.

It reads what the App read of a repository and the project's merge policy, and answers each check's status.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

GITHUB = "https://github.com"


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
    SECRET_SCANNING = "secret_scanning"  # noqa: S105  # a check id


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
    app_slug: str | None = None  # the App's, read when it is not installed on the repository: its install link

    def page(self, path: str = "") -> str:
        return f"{GITHUB}/{self.full_name}{path}"

    @property
    def default_branch(self) -> str:
        return str((self.repo.value or {}).get("default_branch") or "the default branch")
