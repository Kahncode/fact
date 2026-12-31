"""What a chat's agent did ends with its answer: a pure ASGI middleware, as it is known only once the route has run."""

from fact.api.chat_requests import end_act
from fact.core.logging import get_logger
from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = get_logger(__name__)
FAILED = 500  # what the client gets if the app raises before it answers


class ChatActMiddleware:
    """Records how a call let through for a chat ended (`chat_acted` on the request's state), once its answer was sent."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        state = scope.setdefault("state", {})
        status = FAILED

        async def send_noting(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_noting)
        finally:
            if (acted := state.get("chat_acted")) is not None:
                try:
                    async with scope["app"].state.sessions() as session:
                        await end_act(session, state["viewer"], acted, status, state["project"])
                except Exception:
                    log.exception("chat_act_not_ended", request_id=acted.request_id)
