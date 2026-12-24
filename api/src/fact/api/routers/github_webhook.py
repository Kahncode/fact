"""
`POST /api/v1/github/webhook`: the GitHub App's webhook, once hosted (`docs/spec/github.md`, Webhooks).

The `webhook` class: a delivery whose HMAC signature does not match its body is refused (401, `fact.api.auth.webhook`).
A signed one is stored by its `X-GitHub-Delivery` id first, so a repeated delivery does nothing; then it is answered at
once (202, GitHub waits 10 s at most) and handled after the response (`fact.api.webhooks.dispatch.handle`). A delivery whose
handling failed is forgotten, so its redelivery is handled (`fact.api.webhooks.deliveries`).
"""

import json
from datetime import UTC, datetime
from typing import Annotated

from fact.api.auth import WEBHOOK
from fact.api.auth.policy import webhook
from fact.api.deps import get_session
from fact.api.quiet import QuietRepositories
from fact.api.webhooks import payloads
from fact.api.webhooks.dispatch import handle
from fact.core.logging import get_logger
from fact.core.webhook_models import WebhookDelivery
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[WEBHOOK, webhook()])
log = get_logger(__name__)

Session = Annotated[AsyncSession, Depends(get_session)]


class WebhookAck(BaseModel):
    delivery: str
    event: str
    duplicate: bool  # a delivery already received: nothing done


@router.post("/github/webhook", status_code=status.HTTP_202_ACCEPTED)
async def github_webhook(
    request: Request,
    session: Session,
    background: BackgroundTasks,
    x_github_event: Annotated[str, Header(max_length=100)],
    x_github_delivery: Annotated[str, Header(max_length=100)],
) -> WebhookAck:
    """
    Store a signed delivery once and handle it after the response; a repeated delivery id does nothing.

    One about a repository only quiet projects use is answered and forgotten (`fact.api.quiet.QuietRepositories`).
    """
    try:
        payload = json.loads(await request.body())
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"not JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "the payload is not a JSON object")
    quiet: QuietRepositories = request.app.state.quiet_repositories
    if (repo := payloads.repository(payload)) and await quiet.drops(repo):
        log.debug("webhook_dropped_quiet", delivery=x_github_delivery, github_event=x_github_event, repo=repo)
        return WebhookAck(delivery=x_github_delivery, event=x_github_event, duplicate=False)
    session.add(WebhookDelivery(id=x_github_delivery, event=x_github_event, received_at=datetime.now(UTC)))
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        log.info("webhook_duplicate", delivery=x_github_delivery, github_event=x_github_event)
        return WebhookAck(delivery=x_github_delivery, event=x_github_event, duplicate=True)
    log.info("webhook_received", delivery=x_github_delivery, github_event=x_github_event, action=payload.get("action"))
    background.add_task(handle, request.app.state, x_github_delivery, x_github_event, payload)
    return WebhookAck(delivery=x_github_delivery, event=x_github_event, duplicate=False)
