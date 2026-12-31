"""
A person's devices to notify (`docs/spec/notifications.md`, On a device; `fact.api.push`).

The person's own session alone (`account()`): an API token and the service, which is no person, get 403.

- `GET /account/push-key`: the public key a browser subscribes with; 404 when the factory has no secret to derive it.
- `POST /account/devices`: notify a browser (201), from its push subscription; one known already is that device (200).
  What waits already is not sent: the person is looking at fact.
- `PUT /account/devices/{device_id}`: the browser's subscription as it is now, at each visit; 404 once it is gone.
- `DELETE /account/devices/{device_id}`: notify it no more.
- `PUT` and `DELETE /account/views/{view_id}`: what one tab has in view, said again while it is, and that it is hidden.
  It also says which browser the person last used fact in, which is notified first.
- `GET /account/ready-chats`: the chats that wait on the person, and which of them that browser shows a card for.

Another person's device is not found. A browser is one device, its last person's: a subscription sent with the keys
only that browser holds moves to who signed in there last.

`POST /push/deliveries` (`service`) does the checks due: the foreman calls it, as the API has no timers.
"""

from datetime import datetime, timedelta
from http import HTTPStatus
from typing import Annotated

from fact.api.auth import SERVICE, USER
from fact.api.auth.policy import account, service
from fact.api.chat_schemas import ReadyChatOut
from fact.api.deps import get_session
from fact.api.push.delivery import SEEN_FOR, deliver, in_view
from fact.api.push.waiting import waiting_on
from fact.api.push.waiting_chats import read_states, waiting_chats
from fact.api.push.web_push import refused_subscription
from fact.core.access_models import User
from fact.core.db import changed_rows
from fact.core.model_columns import utcnow
from fact.core.push_models import LastUse, OpenView, PushDevice
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")
OWN = [USER, account()]

Session = Annotated[AsyncSession, Depends(get_session)]
ID_CHARS = r"^[A-Za-z0-9-]+$"
ViewId = Annotated[str, Path(min_length=8, max_length=64, pattern=ID_CHARS)]
BrowserId = Annotated[str, Field(min_length=8, max_length=64, pattern=ID_CHARS)]  # the browser makes it, and keeps it
IN_USE_FOR = timedelta(minutes=2)  # how long after a key, a click or a scroll the person still uses fact


class PushKeyOut(BaseModel):
    public_key: str  # base64url: a browser's `applicationServerKey`


class PushCredentials(BaseModel):
    """A browser's `PushSubscription`: where to send, and the keys that encrypt for it."""

    endpoint: str = Field(max_length=2000)
    p256dh: str = Field(max_length=200)
    auth_secret: str = Field(max_length=100)

    @model_validator(mode="after")
    def _sendable(self) -> PushCredentials:
        if refused := refused_subscription(self.endpoint, self.p256dh, self.auth_secret):
            raise ValueError(refused)
        return self


class DeviceIn(BaseModel):
    credentials: PushCredentials  # by this name, no log keeps them (`fact.api.body_capture`)
    browser: BrowserId


class DeviceOut(BaseModel):
    id: int


class ViewIn(BaseModel):
    chat_run_id: str | None = Field(default=None, max_length=64)  # the run of the chat in view
    browser: BrowserId
    used_s_ago: float = Field(ge=0)  # since the person last used the page: by the browser's clock alone, as a span


def _user_id(request: Request) -> int:
    user_id = request.state.viewer.user_id
    assert user_id is not None  # noqa: S101 - `account()` passes a person alone
    return user_id


async def _own(session: AsyncSession, request: Request, device_id: int) -> PushDevice:
    device = await session.get(PushDevice, device_id)
    if device is None or device.user_id != _user_id(request):
        raise HTTPException(HTTPStatus.NOT_FOUND, f"You have no device {device_id}")
    return device


@router.get("/account/push-key", dependencies=OWN)
async def push_key(request: Request) -> PushKeyOut:
    if request.app.state.push is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, "This factory notifies no device: it has no session secret")
    return PushKeyOut(public_key=request.app.state.push.public_key)


@router.post("/account/devices", dependencies=OWN, status_code=HTTPStatus.CREATED)
async def add_device(body: DeviceIn, request: Request, response: Response, session: Session) -> DeviceOut:
    user_id, sent = _user_id(request), body.credentials
    known = await session.scalar(select(PushDevice).where(PushDevice.endpoint == sent.endpoint))
    if known is not None:
        same_browser = (known.p256dh, known.auth_secret) == (sent.p256dh, sent.auth_secret)
        if known.user_id == user_id and same_browser:
            response.status_code = HTTPStatus.OK
            known.browser = body.browser
            await session.commit()
            return DeviceOut(id=known.id)
        if not same_browser:
            raise HTTPException(HTTPStatus.CONFLICT, "This browser is another device: subscribe it again")
        await session.delete(known)  # whoever signed in before is not notified here any more
        await session.flush()
    user = await session.get_one(User, user_id)
    waiting = await waiting_on(session, user, request.state.viewer, {})
    keys = [key for each in waiting for key in each.keys]
    device = PushDevice(user_id=user_id, browser=body.browser, **sent.model_dump(), known=keys, shown=[])
    session.add(device)
    try:
        await session.commit()
    except IntegrityError:  # the same browser at the same moment, from another tab
        raise HTTPException(HTTPStatus.CONFLICT, "This browser was just added") from None
    return DeviceOut(id=device.id)


@router.put("/account/devices/{device_id}", dependencies=OWN)
async def update_device(device_id: int, body: DeviceIn, request: Request, session: Session) -> DeviceOut:
    device = await _own(session, request, device_id)
    for name, value in body.credentials.model_dump().items():
        setattr(device, name, value)
    device.browser = body.browser
    try:
        await session.commit()
    except IntegrityError:
        raise HTTPException(HTTPStatus.CONFLICT, "This browser is another device already") from None
    return DeviceOut(id=device_id)


@router.delete("/account/devices/{device_id}", dependencies=OWN, status_code=HTTPStatus.NO_CONTENT)
async def remove_device(device_id: int, request: Request, session: Session) -> None:
    await session.delete(await _own(session, request, device_id))
    await session.commit()


@router.put("/account/views/{view_id}", dependencies=OWN, status_code=HTTPStatus.NO_CONTENT)
async def set_view(view_id: ViewId, body: ViewIn, request: Request, session: Session) -> None:
    user_id, now = _user_id(request), utcnow()
    used = timedelta(seconds=body.used_s_ago)
    in_use = used < IN_USE_FOR
    word = {
        "chat_run_id": body.chat_run_id,
        "in_use": in_use,
        "browser": body.browser,
        "used_at": now - used if in_use else None,
        "seen_at": now,
    }
    said_again = update(OpenView).where(OpenView.user_id == user_id, OpenView.id == view_id).values(word)
    if not await changed_rows(session, said_again):
        old = delete(OpenView).where(OpenView.user_id == user_id, OpenView.seen_at <= now - SEEN_FOR)
        await session.execute(old)  # tabs that ended without a word
        try:
            async with session.begin_nested():
                session.add(OpenView(user_id=user_id, id=view_id, **word))
        except IntegrityError:  # the tab's word before this one was stored at the same moment
            await session.execute(said_again)
    if in_use:
        await _used_in(session, user_id, body.browser, now - used)
    await session.commit()


async def _used_in(session: AsyncSession, user_id: int, browser: str, used_at: datetime) -> None:
    """Record that the person used fact in `browser` then, unless they used it later in another."""
    later = update(LastUse).where(LastUse.user_id == user_id, LastUse.used_at <= used_at)
    if await changed_rows(session, later.values(browser=browser, used_at=used_at)):
        return
    if await session.get(LastUse, user_id) is None:
        try:
            async with session.begin_nested():
                session.add(LastUse(user_id=user_id, browser=browser, used_at=used_at))
        except IntegrityError:  # another tab's first word, at the same moment
            await session.execute(later.values(browser=browser, used_at=used_at))


@router.delete("/account/views/{view_id}", dependencies=OWN, status_code=HTTPStatus.NO_CONTENT)
async def close_view(view_id: ViewId, request: Request, session: Session) -> None:
    await session.execute(delete(OpenView).where(OpenView.user_id == _user_id(request), OpenView.id == view_id))
    await session.commit()


@router.get("/account/ready-chats", dependencies=OWN)
async def ready_chats(browser: Annotated[BrowserId, Query()], request: Request, session: Session) -> list[ReadyChatOut]:
    """
    List the chats that wait on the person who wrote in them, for the cards of fact in front (`fact.api.push`).

    `card` is false in every browser but the one they use fact in: elsewhere, and while they use none, their devices
    are notified instead.
    """
    user_id, viewer, now = _user_id(request), request.state.viewer, utcnow()
    user = await session.get_one(User, user_id)
    asked = {chat.run_id for chat in await waiting_chats(session, user, viewer, {})}
    states = await read_states(request.app.state.temporal, session, asked)
    view = await in_view(session, user_id, now)
    return [
        ReadyChatOut(
            key=chat.key,
            title=chat.title,
            project=chat.project,
            run_id=chat.run_id,
            message_id=chat.message_id,
            state=chat.state,
            said_s_ago=max((now - chat.said_at).total_seconds(), 0),
            card=browser == view.browser and chat.run_id not in view.chats,
        )
        for chat in await waiting_chats(session, user, viewer, states)
    ]


@router.post("/push/deliveries", dependencies=[SERVICE, service()], status_code=HTTPStatus.NO_CONTENT)
async def deliver_due(request: Request) -> None:
    await deliver(request.app.state)
