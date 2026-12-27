"""
Resolve a `deployment_approval` notification once its job no longer holds the merge (`fact.core.deployment_approvals`).

It stays open until the job finished or its PR merged or closed (the review wait's `details.approval_ended_prs`), its
PR's head moved (a newer notification for the PR, or a review wait opened on another head), or the run ended or its
change set did (`fact.api.notification_resolve`).
"""

from collections.abc import Sequence

from fact.core.deployment_approvals import PREFIX
from fact.core.enums import NotificationType
from fact.core.models import Notification, Step
from sqlalchemy import ColumnElement, not_, or_

IS_APPROVAL = Notification.notification_type == NotificationType.DEPLOYMENT_APPROVAL


def _of(run_id: str, key_parts: Sequence[str]) -> list[ColumnElement[bool]]:
    """Match the run's notifications of each PR, or PR at a head, in `key_parts`."""
    return [Notification.dedupe_key.startswith(f"{run_id}:{PREFIX}{part}:", autoescape=True) for part in key_parts]


def _details(step: Step) -> dict:
    return (step.outputs or {}).get("details") or {}


def older_of(notification: Notification) -> list[ColumnElement[bool]] | None:
    """Match the same PR's earlier approval notifications, which the new one replaces; None for a run-less one."""
    if notification.run_id is None:
        return None
    pr = notification.dedupe_key.removeprefix(f"{notification.run_id}:{PREFIX}").split(":", 1)[0]
    return [
        IS_APPROVAL,
        Notification.run_id == notification.run_id,
        *_of(notification.run_id, [pr]),
        Notification.dedupe_key != notification.dedupe_key,
    ]


def moved_past(step: Step) -> list[ColumnElement[bool]] | None:
    """Match what a review wait just opened leaves behind: the run's notifications of a PR or head it does not wait on."""
    heads = _details(step).get("pr_heads")
    if not heads:
        return None
    return [IS_APPROVAL, Notification.run_id == step.run_id, not_(or_(*_of(step.run_id, heads)))]


def ended_by(step: Step) -> list[ColumnElement[bool]] | None:
    """Match what a finished review wait ended: the approvals of the PRs whose job settled, or which merged or closed."""
    ended = _details(step).get("approval_ended_prs")
    if not ended:
        return None
    return [IS_APPROVAL, Notification.run_id == step.run_id, or_(*_of(step.run_id, ended))]
