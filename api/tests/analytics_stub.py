"""A stub PostHog client for the API tests: it keeps every event sent, and refuses one that could carry free text."""

from dataclasses import dataclass, field
from typing import Any

from fact.api.analytics import TEXT_PROPERTIES, AnalyticsEvent


@dataclass(frozen=True)
class Sent:
    event: str
    person: str | None  # the `distinct_id`: fact's user id, None for no one
    project: int | None  # the property `project`, taken out of `properties`
    properties: dict[str, Any]


@dataclass
class StubPostHog:
    """What `fact.api.analytics` sends through, in order; `shutdown` only counts."""

    sent: list[Sent] = field(default_factory=list)
    shutdowns: int = 0

    def capture(self, event: str, **kwargs: Any) -> None:  # noqa: ANN401 - PostHog's keyword arguments
        properties = dict(kwargs.get("properties") or {})
        assert event in set(AnalyticsEvent), f"{event} is not in the catalog"
        assert "groups" not in kwargs, f"{event} has a group, PostHog's paid add-on"
        for name, value in properties.items():  # ids, enums, counts and durations only
            assert not isinstance(value, str) or name in TEXT_PROPERTIES, f"{event}.{name} is free text: {value!r}"
            assert value is None or isinstance(value, (str, int, float, bool)), f"{event}.{name}: {value!r}"
        self.sent.append(Sent(event, kwargs.get("distinct_id"), properties.pop("project", None), properties))

    def shutdown(self) -> None:
        self.shutdowns += 1

    def of(self, event: AnalyticsEvent) -> list[Sent]:
        """Return the events `event` sent, in order."""
        return [s for s in self.sent if s.event == event]

    def one(self, event: AnalyticsEvent) -> Sent:
        """Return the one `event` sent; fails on none or several."""
        found = self.of(event)
        assert len(found) == 1, f"{event}: {len(found)} sent, {[s.event for s in self.sent]}"
        return found[0]
