"""
The analytics helper (`fact.api.analytics`): off without a key, sent only once its transaction commits, no free text.

The catalog's events at their places are tested beside each place's own tests (`test_analytics_*.py`).
"""

from typing import Any

import pytest
from analytics_stub import StubPostHog
from fact.api import analytics
from fact.api.analytics import DEFAULT_HOST, PENDING, AnalyticsEvent, capture
from fact.core.models import Project
from fact.core.settings import Settings
from fact.core.settings_sections import PostHogSettings
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session


class _Refused:
    def __init__(self, *_args: Any, **_kwargs: Any) -> None:  # noqa: ANN401
        pytest.fail("a PostHog client was created without posthog.api_key")


class _Made:
    made: list[tuple[str, dict[str, Any]]] = []  # noqa: RUF012 - set by each test

    def __init__(self, key: str, **kwargs: Any) -> None:  # noqa: ANN401
        type(self).made.append((key, kwargs))

    def shutdown(self) -> None: ...


@pytest.fixture(autouse=True)
def _no_client_left() -> Any:  # noqa: ANN401
    yield
    analytics.use(None)


def test_without_a_key_no_client_is_created_and_nothing_is_sent(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(analytics, "Posthog", _Refused)

    assert analytics.start(settings) is None
    session = Session()
    capture(session, AnalyticsEvent.RUN_STARTED, person=1, project=1)  # a no-op, no client to send through

    assert not analytics.enabled()
    assert PENDING not in session.info


def test_with_a_key_the_client_sends_to_posthog_eu_without_geoip(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_Made, "made", [])
    monkeypatch.setattr(analytics, "Posthog", _Made)

    analytics.start(settings.model_copy(update={"posthog": PostHogSettings(api_key="phc_key")}))

    assert _Made.made == [("phc_key", {"host": DEFAULT_HOST, "disable_geoip": True})]


async def _project_id(app: FastAPI) -> int:
    async with app.state.sessions() as session:
        found = await session.scalar(select(Project.id).where(Project.name == "fact"))
    assert found is not None
    return found


async def test_an_event_is_sent_only_once_its_transaction_commits(app: FastAPI, posthog: StubPostHog) -> None:
    project = await _project_id(app)
    async with app.state.sessions() as session:
        capture(session, AnalyticsEvent.TASK_DROPPED, person=7, project=project, properties={"seconds": 3})
        await session.flush()
        assert posthog.sent == []  # recorded, not committed
        await session.commit()

    sent = posthog.one(AnalyticsEvent.TASK_DROPPED)
    assert (sent.person, sent.project, sent.properties) == ("7", project, {"seconds": 3})


async def test_a_rolled_back_transaction_sends_nothing(app: FastAPI, posthog: StubPostHog) -> None:
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == "fact"))  # what the request recorded
        assert project is not None
        project.paused = True
        capture(session, AnalyticsEvent.TASK_DROPPED, person=7, project=project.id)
        await session.rollback()
        await session.commit()  # a later commit of the same session sends nothing of it either

    assert posthog.sent == []


async def test_scheduler_work_has_its_project_and_no_person(app: FastAPI, posthog: StubPostHog) -> None:
    async with app.state.sessions() as session:
        capture(session, AnalyticsEvent.RUN_STARTED, person=None, project=3, properties={"trigger": "scheduler"})
        await session.commit()

    sent = posthog.one(AnalyticsEvent.RUN_STARTED)
    assert (sent.person, sent.project) == (None, 3)


async def test_free_text_never_leaves_fact(app: FastAPI, posthog: StubPostHog) -> None:
    properties = {"title": "Fix the login page", "body": {"text": "secret"}, "outcome": "failed", "steps": 4}

    async with app.state.sessions() as session:
        capture(session, AnalyticsEvent.RUN_ENDED, person=None, project=3, properties=properties)
        await session.commit()

    assert posthog.one(AnalyticsEvent.RUN_ENDED).properties == {"outcome": "failed", "steps": 4}


def test_the_stub_refuses_a_payload_with_free_text() -> None:
    with pytest.raises(AssertionError, match="free text"):
        StubPostHog().capture("run_ended", properties={"summary": "the agent said..."})


class _Failing(StubPostHog):
    def capture(self, event: str, **kwargs: Any) -> None:  # noqa: ANN401, ARG002
        msg = "PostHog is down"
        raise RuntimeError(msg)


async def test_a_failure_to_send_never_fails_the_caller(app: FastAPI) -> None:
    analytics.use(_Failing())

    async with app.state.sessions() as session:
        capture(session, AnalyticsEvent.RUN_STARTED, person=None, project=3)
        await session.commit()  # logs, raises nothing
