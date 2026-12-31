"""
The checks due, done: what each device of their people is sent now, recorded, then sent.

Several may run at once (a chat's reply, the foreman's call, another API): a device's new state is written only over
the one it was decided from (`push_devices.version`), so one of them sends. It is written before the send, so nothing
is sent twice; a send that fails puts its group's old state back, and one worth another try asks for a check of its
person, later at each failure.

The device where a person last used fact is notified first (`last_uses`). What their others wait for is a check of the
person due then, a row as any other, so a restart loses none; nobody else first, all are notified at once.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from operator import attrgetter

from fact.api.auth.access import Principal, Viewer, load_access
from fact.api.push.decision import OTHERS_WAIT, InView, Message, decide, group_of
from fact.api.push.waiting import waiting_on
from fact.api.push.waiting_chats import States, read_states, waiting_chats
from fact.api.push.web_push import Sent
from fact.core.access_models import ProjectAccess, User
from fact.core.db import changed_rows
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.push_models import LastUse, OpenView, PushCheck, PushDevice
from sqlalchemy import delete, exists, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)

SEEN_FOR = timedelta(seconds=45)  # how long a tab counts as in view after it last said so: it says so every 30 s
CHECKS_AT_ONCE = 500
SENDS_AT_ONCE = 10
RETRY_MAX_MINUTES = 60


@dataclass(frozen=True)
class Send:
    """A device's messages, a group's each, which moved its state from `was` to `now`, that of `version`."""

    device_id: int
    user_id: int
    endpoint: str
    p256dh: str
    auth_secret: str
    messages: tuple[Message, ...]
    version: int
    was: tuple[list[str], list[str]]  # known, shown
    now: tuple[list[str], list[str]]


async def deliver(state: State) -> None:
    """Do every check due now. It never raises for a send: what it could not send is due again."""
    while await _deliver_page(state):
        pass


async def deliver_soon(state: State) -> None:
    """Do the checks due now, after a response (a background task): a failure is logged, the foreman's call follows."""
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
            people = await _viewers(state, session, checks)
            states = await _chat_states(state, session, people)
            await session.commit()  # asking may take seconds: what waits is read again, as it is now
            for user, viewer in people:
                sends += await _decide_for(session, user, viewer, states, now)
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


async def _viewers(state: State, session: AsyncSession, checks: Sequence[PushCheck]) -> list[tuple[User, Viewer]]:
    people = [(user, await viewer_of_user(state, session, user)) for user in await _people(session, checks)]
    return [(user, viewer) for user, viewer in people if viewer is not None]


async def _chat_states(state: State, session: AsyncSession, people: Sequence[tuple[User, Viewer]]) -> States:
    """Ask what each chat that may wait on one of these people asks of them, once per chat."""
    chats = {chat.run_id for user, viewer in people for chat in await waiting_chats(session, user, viewer, {})}
    return await read_states(state.temporal, session, chats)


async def viewer_of_user(state: State, session: AsyncSession, user: User) -> Viewer | None:
    """Return the person as access sees them, without a request."""
    viewer = Viewer(Principal.USER, user_id=user.id, supabase_id=user.supabase_id)
    return await load_access(session, viewer, state.settings.access.max_age)


async def in_view(session: AsyncSession, user_id: int, now: datetime) -> InView:
    query = select(OpenView).where(OpenView.user_id == user_id, OpenView.seen_at > now - SEEN_FOR)
    views = list(await session.scalars(query))
    chats = frozenset(view.chat_run_id for view in views if view.chat_run_id is not None)
    used = [view for view in views if view.in_use]
    last = max((view for view in used if view.used_at is not None), key=attrgetter("used_at"), default=None)
    return InView(chats, in_use=bool(used), browser=last.browser if last else None)


async def _decide_for(session: AsyncSession, user: User, viewer: Viewer, states: States, now: datetime) -> list[Send]:
    """Record what each of the person's devices is sent now, in the caller's transaction, and return it."""
    waiting = await waiting_on(session, user, viewer, states)
    view = await in_view(session, user.id, now)
    sends = []
    query = select(PushDevice).where(PushDevice.user_id == user.id).order_by(PushDevice.id)
    devices = list(await session.scalars(query))
    used = await session.scalar(select(LastUse.browser).where(LastUse.user_id == user.id))
    used_first = any(device.browser == used for device in devices if used is not None)
    looks = []
    for device in devices:
        known, shown, version = device.known, device.shown, device.version
        later = OTHERS_WAIT if used_first and device.browser != used else timedelta()
        decision = decide(waiting, known, shown, view, now, others_wait=later)
        if decision.look_at is not None:
            looks.append(decision.look_at)
        if decision.known == known and decision.shown == shown and not decision.messages:
            continue
        if not await _moved(session, device.id, version, known=decision.known, shown=decision.shown):
            # another delivery decided for this device meanwhile, maybe before what this one saw: look again
            session.add(PushCheck(user_id=user.id, due_at=now))
            continue
        if decision.messages:
            keys = (device.endpoint, device.p256dh, device.auth_secret)
            moved = ((known, shown), (decision.known, decision.shown))
            sends.append(Send(device.id, user.id, *keys, decision.messages, version + 1, *moved))
    if looks:
        await _look_again(session, user.id, now, min(looks))
    return sends


async def _look_again(session: AsyncSession, user_id: int, now: datetime, at: datetime) -> None:
    """Ask for a check of the person at `at`, unless one comes before: it then asks for this one again."""
    asked = exists().where(PushCheck.user_id == user_id, PushCheck.due_at > now, PushCheck.due_at <= at)
    if not await session.scalar(select(asked)):
        session.add(PushCheck(user_id=user_id, due_at=at))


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
    keys = (each.endpoint, each.p256dh, each.auth_secret)
    async with limit:
        sent = {message.group: await state.push.send(*keys, message) for message in each.messages}
        async with state.sessions() as session:
            device = await session.get(PushDevice, each.device_id)
            if device is None:
                return
            if Sent.GONE in sent.values():
                await session.execute(
                    delete(PushDevice).where(PushDevice.id == device.id, PushDevice.endpoint == each.endpoint)
                )
                session.add(PushCheck(user_id=each.user_id, due_at=utcnow()))  # their others no longer wait after it
            elif unsent := {group for group, answer in sent.items() if answer is not Sent.ACCEPTED}:
                known, shown = (
                    [key for key in was if group_of(key) in unsent]
                    + [key for key in now if group_of(key) not in unsent]
                    for was, now in zip(each.was, each.now, strict=True)
                )
                put_back = await _moved(session, device.id, each.version, known=known, shown=shown)
                if put_back and Sent.FAILED in sent.values():
                    minutes = min(2**device.failures, RETRY_MAX_MINUTES)
                    session.add(PushCheck(user_id=each.user_id, due_at=utcnow() + timedelta(minutes=minutes)))
                    device.failures = min(device.failures + 1, RETRY_MAX_MINUTES)
            elif device.failures:
                device.failures = 0
            await session.commit()
