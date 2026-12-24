"""
Product analytics (`docs/spec/telemetry.md`, Product analytics): fact's product events, sent to PostHog.

`capture(session, event, person=, project=, properties=)` queues an event of the catalog (`AnalyticsEvent`) on the
session's transaction; the session class (`fact.api.events.session_class`, through `listen`) sends what a commit
recorded once it committed and drops what a rollback undid. `capture(COMMITTED, ...)` sends at once, for a caller
whose transaction committed already. Sending is best effort: PostHog's client queues and sends from its own thread, and
a failure logs, never failing the request.

Nothing is sent, and no PostHog client is created, without `posthog.api_key` (`start`): dev, self-hosted factories and
tests send nothing. The event's person is fact's user id (never an email), None for work the scheduler or the factory
does, which PostHog records with no person. Its project is the plain property `project` (the project's id), never a
PostHog group, which is a paid add-on.

Properties are ids, enums, counts and durations only, never a title, body, message, path or code: a string is kept only
for a property of `TEXT_PROPERTIES` (an id or an enum value); any other string, and any value that is not a number, a
boolean or None, is dropped with an error log, so free text never leaves fact.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Final, Protocol

from fact.core.logging import get_logger
from fact.core.settings import Settings
from posthog import Posthog
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session, SessionTransaction

log = get_logger(__name__)

DEFAULT_HOST = "https://eu.i.posthog.com"  # PostHog's EU cloud
PENDING = "fact.analytics.pending"  # `Session.info` key: the events the transaction captured, sent at its commit
PROJECT = "project"  # the property naming an event's project, by its id


class AnalyticsEvent(StrEnum):
    """The catalog: the only events fact sends (`docs/spec/telemetry.md`, Product analytics)."""

    PROJECT_REGISTERED = "project_registered"
    PROJECT_ACTIVATED = "project_activated"
    RUN_STARTED = "run_started"
    RUN_ENDED = "run_ended"
    GATE_ANSWERED = "gate_answered"
    INBOX_ITEM_RESOLVED = "inbox_item_resolved"
    TASK_MARKED_READY = "task_marked_ready"
    TASK_DROPPED = "task_dropped"
    TASK_RELEASED = "task_released"
    CHAT_MESSAGE_SENT = "chat_message_sent"
    PLAN_COMMITTED = "plan_committed"
    CHANGE_SET_MERGED = "change_set_merged"


# The properties that may carry a string: ids and enum values, never free text.
TEXT_PROPERTIES: Final = frozenset(
    {
        "answer",  # `GateDecision`
        "cost_bucket",  # `fact.api.analytics_runs.CostBucket`
        "how",  # `fact.api.analytics_tasks.Resolution`
        "merge_review",  # `MergeReview`
        "need",  # `HumanNeed`
        "notification_type",  # `NotificationType`
        "outcome",  # `RunOutcome`
        "pool_type",  # a runner pool's type (`docker`, `local`, `github`)
        "run_id",  # fact's run id
        "task_source",  # `OnboardingChoices.task_source`
        "trigger",  # `RunTrigger`
        "workflow",  # the workflow's registered name, code a project declares
    }
)

type Value = str | int | float | bool | None


class Client(Protocol):
    """What fact calls of PostHog's client (`posthog.Posthog`); tests pass a stub."""

    def capture(self, event: str, **kwargs: Any) -> object: ...  # noqa: ANN401 - PostHog's keyword arguments

    def shutdown(self) -> None: ...


class _Committed:
    """The marker of `capture`'s first argument for a caller whose transaction committed already."""


COMMITTED: Final = _Committed()


@dataclass
class _State:
    client: Client | None = None


_STATE = _State()


@dataclass(frozen=True)
class Captured:
    """One event as `capture` sends it: its person (None: no one), its project's id and its cleaned properties."""

    event: AnalyticsEvent
    person: int | None
    project: int | None
    properties: dict[str, Value] = field(default_factory=dict)


def start(settings: Settings) -> Client | None:
    """Create the PostHog client when `posthog.api_key` is set, else none (and send nothing); the one used until `stop`."""
    stop()
    if not settings.posthog.api_key:
        return None
    host = settings.posthog.host or DEFAULT_HOST
    _STATE.client = Posthog(settings.posthog.api_key, host=host, disable_geoip=True)
    return _STATE.client


def use(client: Client | None) -> None:
    """Send through `client` (a stub in tests); None sends nothing."""
    _STATE.client = client


def stop() -> None:
    """Send what is queued, then stop the client: at the end of the process."""
    client, _STATE.client = _STATE.client, None
    if client is None:
        return
    try:
        client.shutdown()
    except Exception:
        log.warning("analytics_shutdown_failed", exc_info=True)


def enabled() -> bool:
    """Whether events are sent: a caller skips the reads an event needs when not."""
    return _STATE.client is not None


def capture(
    session: AsyncSession | Session | _Committed,
    analytics_event: AnalyticsEvent,
    *,
    person: int | None,
    project: int | None,
    properties: Mapping[str, object] | None = None,
) -> None:
    """Send the event once `session` commits (`COMMITTED`: now); nothing without a client."""
    if _STATE.client is None:
        return
    captured = Captured(analytics_event, person, project, _cleaned(analytics_event, properties or {}))
    if isinstance(session, _Committed):
        _send(captured)
        return
    sync = session.sync_session if isinstance(session, AsyncSession) else session
    sync.info.setdefault(PENDING, []).append(captured)


def _cleaned(analytics_event: AnalyticsEvent, properties: Mapping[str, object]) -> dict[str, Value]:
    """Keep ids, enums, counts and durations; drop, and log as a bug, anything that could be text."""
    kept: dict[str, Value] = {}
    for name, value in properties.items():
        if isinstance(value, StrEnum):
            value = value.value  # noqa: PLW2901 - its plain value
        if (
            value is None
            or isinstance(value, (bool, int, float))
            or (isinstance(value, str) and name in TEXT_PROPERTIES)
        ):
            kept[name] = value
            continue
        log.error("analytics_property_refused", analytics_event=analytics_event.value, property=name)
    return kept


def _send(captured: Captured) -> None:
    client = _STATE.client
    if client is None:
        return
    properties = dict(captured.properties)
    if captured.project is not None:
        properties[PROJECT] = captured.project
    kwargs: dict[str, Any] = {"properties": properties}
    if captured.person is not None:
        kwargs["distinct_id"] = str(captured.person)  # none: PostHog records the event with no person
    try:
        client.capture(captured.event.value, **kwargs)
    except Exception:
        log.warning("analytics_capture_failed", analytics_event=captured.event.value, exc_info=True)


def _after_commit(session: Session) -> None:
    for captured in session.info.pop(PENDING, []):
        _send(captured)


def _after_soft_rollback(session: Session, previous_transaction: SessionTransaction) -> None:
    if not previous_transaction.nested:  # the transaction itself, not a savepoint within it
        session.info.pop(PENDING, None)


def listen(cls: type[Session]) -> None:
    """Send the events a session of `cls` captured once it commits; drop them when it rolls back."""
    event.listen(cls, "after_commit", _after_commit)
    event.listen(cls, "after_soft_rollback", _after_soft_rollback)
