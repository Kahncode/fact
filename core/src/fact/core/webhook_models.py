"""ORM model of the GitHub webhook deliveries received (`fact.api.routers.github_webhook`), apart for its size."""

from datetime import datetime

from fact.core.db import Base
from fact.core.model_columns import UTCDateTime
from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column


class WebhookDelivery(Base):
    """One delivery GitHub sent, by its `X-GitHub-Delivery` id: a second one with the same id does nothing."""

    __tablename__ = "webhook_deliveries"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)  # `X-GitHub-Delivery`
    event: Mapped[str] = mapped_column(String(100))  # `X-GitHub-Event`
    received_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)  # pruned by age
