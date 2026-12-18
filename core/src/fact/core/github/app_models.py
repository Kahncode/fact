"""
What the fact GitHub App deals in: its installations and their tokens, its own info and bot identity, its config error.

Token values are never logged and never appear in `repr()`.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime

from fact.core.github.client import GitHubError

_FULL_NAME = re.compile(r"^[A-Za-z0-9-]+/(?!\.\.?$)[A-Za-z0-9._-]+$")


class GitHubAppConfigError(GitHubError):
    """The App ID or private key is missing or unreadable."""


@dataclass(frozen=True)
class Installation:
    id: int
    account: str


@dataclass(frozen=True)
class InstallationToken:
    token: str = field(repr=False)
    expires_at: datetime
    installation: Installation
    # what the installation granted the token, such as `{"contents": "write"}`, as GitHub answered the mint
    permissions: Mapping[str, str] = field(default_factory=dict, compare=False)


@dataclass(frozen=True)
class AppInfo:
    id: int
    slug: str
    name: str


def install_url(slug: str) -> str:
    """Return the App's install page, which installs it or adds repositories to it, and carries a `state` back."""
    return f"https://github.com/apps/{slug}/installations/new"


@dataclass(frozen=True)
class BotIdentity:
    """Commit author for fact[bot]: `name` is `<slug>[bot]`, `email` its GitHub noreply address."""

    slug: str
    name: str
    email: str


def split_full_name(full_name: str) -> tuple[str, str]:
    """Validate `owner/repo` and split it; `ValueError` if it is not one."""
    if not _FULL_NAME.match(full_name):
        msg = f"repository must be 'owner/repo', got {full_name!r}"
        raise ValueError(msg)
    owner, _, repo = full_name.partition("/")
    return owner, repo
