"""
The keys that name a held deployment approval's notification (`deployment_approval`).

The workflow that sends it (`fact.sdk.deployment_waits`) and the API that resolves it (`fact.api.deployment_resolve`)
share them. A run's notification is keyed by its PR, the PR's head, the checks still waiting and how often a waiting job of
the PR had finished before, so a new head, a job left waiting after another finished, or a re-run job waiting again on the
same head sends its own. Plain functions of data only, so workflow code can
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


def approval_key(pr: PRRef, checks: Iterable[str], settled: int) -> str:
    """
    Return the notification's key, before the run's id is put in front of it.

    `settled` counts the finished waits of the PR: a resolved notification is not reopened, so a later wait needs a new key.
    """
    key = f"{PREFIX}{head_key(pr)}:{','.join(sorted(set(checks)))}"
    return f"{key}:{settled}" if settled else key
