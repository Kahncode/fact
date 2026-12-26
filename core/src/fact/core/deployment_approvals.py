"""
The keys that name a held deployment approval's notification (`deployment_approval`).

The workflow that sends it (`fact.sdk.deployment_waits`) and the API that resolves it (`fact.api.deployment_resolve`)
share them. A run's notification is keyed by its PR, the PR's head and the checks still waiting, so a new head whose job waits
again, or a job left waiting after another finished, sends its own. Plain functions of data only, so workflow code can
import this module.
"""

from collections.abc import Iterable

from fact.core.types import PRRef

PREFIX = "deployment_approval:"


def pr_key(pr: PRRef) -> str:
    return f"{pr.repo}#{pr.number}"


def head_key(pr: PRRef) -> str:
    """Name the PR at its head."""
    return f"{pr_key(pr)}:{pr.head_sha}"


def approval_key(pr: PRRef, checks: Iterable[str]) -> str:
    """Return the notification's key, before the run's id is put in front of it."""
    return f"{PREFIX}{head_key(pr)}:{','.join(sorted(set(checks)))}"
