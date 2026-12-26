"""
The checks due, done: what each device of their people is sent now, recorded, then sent.

Several may run at once (a chat's reply, the task sync's call, another API): a device's new state is written only over
the one it was decided from (`push_devices.version`), so one of them sends. It is written before the send, so nothing
is sent twice; a send that fails puts the old state back, and one worth another try asks for a check of its person,
later at each failure.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from fact.api.auth.access import Principal, Viewer, load_access
from fact.api.push.decision import InView, decide
from fact.api.push.waiting import waiting_on
from fact.api.push.web_push import Sent
from fact.core.access_models import ProjectAccess, User
from fact.core.db import changed_rows
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.push_models import OpenView, PushCheck, PushDevice
from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)

SEEN_FOR = timedelta(seconds=45)  # how long a tab counts as in view after it last said so: it says so every 30 s
CHECKS_AT_ONCE = 500
SENDS_AT_ONCE = 10
RETRY_MAX_MINUTES = 60


@dataclass(frozen=True)
class Send:
    """One message to a device, whose state it moved from `known` and `shown` to that of `version`."""

    device_id: int
    user_id: int
    endpoint: str
    p256dh: str
    auth_secret: str
    message: bytes
    alert: bool
    version: int
    known: list[str]
    shown: list[str]


async def deliver(state: State) -> None:
    """Do every check due now. It never raises for a send: what it could not send is due again."""
    while await _deliver_page(state):
        pass


async def deliver_soon(state: State) -> None:
    """Do the checks due now, after a response (a background task): a failure is logged, the task sync's call follows."""
    try:
        await deliver(state)
    except Exception:
        log.exception("push_delivery_failed")


async def _deliver_page(state: State) -> bool:
    """Do the oldest checks due now; False when there is none."""
    now = utcnow()
    async with state.sessions() as session:
        query = select(PushCheck).where(PushCheck.due_at <= now).order_by(PushCheck.due_at, PushCheck.id)
        checks = list(await session.scalars(query.limit(CHECKS_AT_ONCE)))
        if not checks:
            return False
        sends: list[Send] = []
        if state.push is not None:
            for user in await _people(session, checks):
                sends += await _decide_for(state, session, user, now)
        await session.execute(delete(PushCheck).where(PushCheck.id.in_([check.id for check in checks])))
        await session.commit()
    limit = asyncio.Semaphore(SENDS_AT_ONCE)
    await asyncio.gather(*(_send(state, limit, each) for each in sends))
    return True


async def _people(session: AsyncSession, checks: Sequence[PushCheck]) -> list[User]:
    """Return the people with a device the checks are about."""
    query = select(User).where(User.id.in_(select(PushDevice.user_id))).order_by(User.id)
    if not any(check.project_id is None and check.user_id is None for check in checks):
        projects = {check.project_id for check in checks if check.project_id is not None}
        members = select(ProjectAccess.user_id).where(ProjectAccess.project_id.in_(projects))
        asked = User.id.in_({check.user_id for check in checks if check.user_id is not None})
        # a factory admin has no role on the internal projects
        query = query.where(or_(asked, User.id.in_(members), User.factory_admin.is_(True)) if projects else asked)
    return list(await session.scalars(query))


async def viewer_of_user(state: State, session: AsyncSession, user: User) -> Viewer | None:
    """Return the person as access sees them, without a request."""
    viewer = Viewer(Principal.USER, user_id=user.id, supabase_id=user.supabase_id)
    return await load_access(session, viewer, state.settings.access.max_age)


async def _in_view(session: AsyncSession, user_id: int, now: datetime) -> InView:
    query = select(OpenView).where(OpenView.user_id == user_id, OpenView.seen_at > now - SEEN_FOR)
    views = list(await session.scalars(query))
    chats = frozenset(view.chat_run_id for view in views if view.chat_run_id is not None)
    return InView(chats, in_use=any(view.in_use for view in views))


async def _decide_for(state: State, session: AsyncSession, user: User, now: datetime) -> list[Send]:
    """Record what each of the person's devices is sent now, in the caller's transaction, and return it."""
    if (viewer := await viewer_of_user(state, session, user)) is None:
        return []
    waiting = await waiting_on(session, user, viewer)
    view = await _in_view(session, user.id, now)
    sends = []
    devices = select(PushDevice).where(PushDevice.user_id == user.id).order_by(PushDevice.id)
    for device in await session.scalars(devices):
        known, shown, version = device.known, device.shown, device.version
        decision = decide(waiting, known, shown, view, now)
        if decision.known == known and decision.shown == shown and decision.message is None:
            continue
        if not await _moved(session, device.id, version, known=decision.known, shown=decision.shown):
            # another delivery decided for this device meanwhile, maybe before what this one saw: look again
            session.add(PushCheck(user_id=user.id, due_at=now))
            continue
        if decision.message is not None:
            keys = (device.endpoint, device.p256dh, device.auth_secret)
            sends.append(Send(device.id, user.id, *keys, decision.message, decision.alert, version + 1, known, shown))
    return sends


async def _moved(session: AsyncSession, device_id: int, version: int, **values: object) -> bool:
    """Write the device's state over that of `version`; False when it is no longer the one there."""
    done = await changed_rows(
        session,
        update(PushDevice)
        .where(PushDevice.id == device_id, PushDevice.version == version)
        .values(version=version + 1, **values)
        .execution_options(synchronize_session=False),
    )
    return done == 1


async def _send(state: State, limit: asyncio.Semaphore, each: Send) -> None:
    async with limit:
        sent = await state.push.send(each.endpoint, each.p256dh, each.auth_secret, each.message, alert=each.alert)
        async with state.sessions() as session:
            device = await session.get(PushDevice, each.device_id)
            if device is None:
                return
            if sent is Sent.GONE:
                await session.execute(
                    delete(PushDevice).where(PushDevice.id == device.id, PushDevice.endpoint == each.endpoint)
                )
            elif sent is Sent.ACCEPTED:
                if device.failures:
                    device.failures = 0
            else:
                put_back = await _moved(session, device.id, each.version, known=each.known, shown=each.shown)
                if put_back and sent is Sent.FAILED:
                    minutes = min(2**device.failures, RETRY_MAX_MINUTES)
                    session.add(PushCheck(user_id=each.user_id, due_at=utcnow() + timedelta(minutes=minutes)))
                    device.failures = min(device.failures + 1, RETRY_MAX_MINUTES)
            await session.commit()
