"""GitHub access as the fact GitHub App."""

from fact.core.github.app import (
    AppInfo,
    BotIdentity,
    GitHubApp,
    GitHubAppConfigError,
    Installation,
    InstallationToken,
    shared_app,
    split_full_name,
)
from fact.core.github.authorship import app_bodies, bot_login, by_app
from fact.core.github.client import (
    GitHubAuthError,
    GitHubError,
    GitHubForbiddenError,
    GitHubNotFoundError,
    github_client,
    revoke_token,
)
from fact.core.github.etags import ETagCache
from fact.core.github.labels import (
    AUTO_MERGE_LABEL,
    FACT_LABELS,
    NEEDS_REVIEW_LABEL,
    Label,
    LabelAction,
    LabelChange,
    sync_labels,
)

__all__ = [
    "AUTO_MERGE_LABEL",
    "FACT_LABELS",
    "NEEDS_REVIEW_LABEL",
    "AppInfo",
    "BotIdentity",
    "ETagCache",
    "GitHubApp",
    "GitHubAppConfigError",
    "GitHubAuthError",
    "GitHubError",
    "GitHubForbiddenError",
    "GitHubNotFoundError",
    "Installation",
    "InstallationToken",
    "Label",
    "LabelAction",
    "LabelChange",
    "app_bodies",
    "bot_login",
    "by_app",
    "github_client",
    "revoke_token",
    "shared_app",
    "split_full_name",
    "sync_labels",
]
