"""
What a step does when the GitHub client scrubbed what it posted (`fact.core.github.scrubbing`).

`19-cloud.md`, Posts to GitHub: the text went out scrubbed, the step gets a warning on its outputs (`outputs.warning`, saying where) and the
run's project one `secret_scrubbed` notification per run and step, dedupe `<run id>:secret_scrubbed:<step id>`, so a
retried activity sends no second one (`11-ui-and-notifications.md`). Both say where and what matched (a held secret by
name, or the betterleaks rule), never the value, and that a real secret should be rotated. Severity `error` when a
secret the process holds matched, `warning` for a rule's finding alone.

`fact.worker.reporting` does it for every reported step; an activity posting for a step it does not report (the
replies of a conversation) calls `report_scrubbed` itself. An activity that posts for no step at all (`apply_proposal`,
`report_status`, `post_comment`) wraps its posts in `notify_scrubbed`: there is no step to warn on, but the project still
gets its one notification, keyed by the run and the activity (`<run id>:secret_scrubbed:apply_proposal`).

A push is not scrubbed but checked (`fact.worker.push_check`): a betterleaks finding alone in the pushed commits is pushed,
and the step that pushed gets the same warning and notification (`push_warning`, `pushed_notification`), with the step's key.
"""

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fact.core.activity_contract import NotifyInput
from fact.core.enums import NotificationSeverity, NotificationType
from fact.core.github import ScrubbedField, scrubbed_posts
from fact.core.logging import get_logger
from fact.worker.push_check import PushFinding

log = get_logger(__name__)

API_PREFIX = "/api/v1"
TITLE_MAX = 300


def _places(fields: Sequence[ScrubbedField]) -> list[str]:
    return list(dict.fromkeys(f.where for f in fields))


def _matched(fields: Sequence[ScrubbedField]) -> list[str]:
    """Each thing that matched, once: `the service token (a secret fact holds)`, `github-pat (a token shape)`."""
    out: dict[str, None] = {}
    for field in fields:
        for finding in field.findings:
            name = f"{finding.held} (a secret fact holds)" if finding.held else f"{finding.rule} (a token shape)"
            out.setdefault(name)
    return list(out)


def scrub_warning(fields: Sequence[ScrubbedField]) -> str:
    """Return the step's warning: where a secret was scrubbed from what it posted, and what matched."""
    return (
        f"a secret was scrubbed from {', '.join(_places(fields))} before it was posted to GitHub "
        f"(matched: {', '.join(_matched(fields))}); rotate it if it is a real secret"
    )


def dedupe_key(run_id: str, step_id: str) -> str:
    return f"{run_id}:secret_scrubbed:{step_id}"[:TITLE_MAX]


def scrubbed_notification(run_id: str, step_id: str, fields: Sequence[ScrubbedField]) -> NotifyInput:
    """Return the run's one `secret_scrubbed` notification for the step `step_id` (its row, or `<stage>-<attempt>`)."""
    places = _places(fields)
    held = any(f.held for f in fields)
    body = (
        f"fact posted {', '.join(places)} with `[scrubbed]` where a secret was. Matched: "
        f"{', '.join(_matched(fields))}. The value never reached GitHub, but an agent or a step wrote it: "
        f"if it is a real secret, rotate it."
    )
    return NotifyInput(
        run_id=run_id,
        notification_type=NotificationType.SECRET_SCRUBBED,
        severity=NotificationSeverity.ERROR if held else NotificationSeverity.WARNING,
        title=f"A secret was scrubbed from {places[0]}"[:TITLE_MAX],
        body=body,
        dedupe_key=dedupe_key(run_id, step_id),
    )


def push_warning(findings: Sequence[PushFinding]) -> str:
    """Return a push's warning: betterleaks found a secret in the commits it pushed, none fact holds (by rule, never the value)."""
    listed = "; ".join(str(finding) for finding in findings)
    return (
        f"betterleaks found a secret in the pushed commits ({listed}); it is no secret fact holds, so they were pushed:"
        " rotate it if it is a real secret"
    )


def pushed_notification(run_id: str, step_id: str, findings: Sequence[PushFinding]) -> NotifyInput:
    """Return the run's one `secret_scrubbed` for a step that pushed commits in which betterleaks found a secret."""
    listed = "; ".join(str(finding) for finding in findings)
    body = (
        f"fact pushed commits in which betterleaks found a secret: {listed}. It is no secret fact holds, so the push"
        " went on (a test fixture never blocks a run). If it is a real secret, remove it from the branch and rotate it."
    )
    return NotifyInput(
        run_id=run_id,
        notification_type=NotificationType.SECRET_SCRUBBED,
        severity=NotificationSeverity.WARNING,
        title=f"A pushed commit may hold a secret: {findings[0].file or 'a commit message'}"[:TITLE_MAX],
        body=body,
        dedupe_key=dedupe_key(run_id, step_id),
    )


async def send_notification(http: httpx.AsyncClient, api_url: str, notification: NotifyInput) -> None:
    """Send it through the API (the control worker's `POST /notifications`); best effort: a failure is logged."""
    url = api_url.rstrip("/") + API_PREFIX + "/notifications"
    try:
        response = await http.post(url, json=notification.model_dump(mode="json"))
        response.raise_for_status()
    except httpx.HTTPError as exc:
        log.warning("secret_scrubbed_not_notified", dedupe_key=notification.dedupe_key, error=str(exc))


async def report_scrubbed(  # noqa: PLR0913 - the step, what it posted, and the way to the API
    http: httpx.AsyncClient,
    api_url: str,
    *,
    run_id: str,
    step_id: str,
    step_outputs: dict[str, Any],
    fields: Sequence[ScrubbedField],
) -> None:
    """
    Put the warning on a step this activity does not report (its row `step_id`, whose outputs are `step_outputs`).

    And send the notification. Best effort: a failure is logged, as the text was posted scrubbed whatever happens.
    """
    if not fields:
        return
    warning = scrub_warning(fields)
    earlier = step_outputs.get("warning")
    outputs = {k: v for k, v in step_outputs.items() if k != "step_id"}
    outputs["warning"] = f"{earlier}\n{warning}" if earlier and warning not in str(earlier) else warning
    url = f"{api_url.rstrip('/')}{API_PREFIX}/steps/{step_id}"
    try:
        (await http.patch(url, json={"outputs": outputs})).raise_for_status()
    except httpx.HTTPError as exc:
        log.warning("secret_scrubbed_warning_not_recorded", step_id=step_id, error=str(exc))
    await send_notification(http, api_url, scrubbed_notification(run_id, step_id, fields))


@asynccontextmanager
async def notify_scrubbed(
    http: httpx.AsyncClient | None, api_url: str | None, run_id: str, source: str
) -> AsyncIterator[list[ScrubbedField]]:
    """
    Collect what the posts of the block scrubbed; then send the run's one `secret_scrubbed` for `source`.

    For an activity that posts for no step (`source` names it, and what it posted when it runs more than once in a
    run): the dedupe key is `<run id>:secret_scrubbed:<source>`, so a retried attempt sends no second one. Sent even
    when the block raises, as what was posted before stays posted; best effort, and logged when there is no API.
    """
    with scrubbed_posts() as fields:
        try:
            yield fields
        finally:
            if fields:
                if http is None or api_url is None:
                    log.warning("secret_scrubbed_not_reported", reason="no API", source=source)
                else:
                    await send_notification(http, api_url, scrubbed_notification(run_id, source, fields))
