"""ORM models of auth (`fact.api.auth`): the local sign-in codes and the pool tokens, apart from `fact.core.models`."""

from datetime import datetime

from fact.core.db import Base
from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column


class SignInCode(Base):
    """A one-time code `fact dev`'s sign-in URL carries: stored hashed, used once, valid until `expires_at`."""

    __tablename__ = "sign_in_codes"

    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)  # SHA-256 hex of the code
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PoolToken(Base):
    """
    A runner pool's token (`fact.api.auth.pool_tokens`): the long-lived key its runners join with, stored hashed.

    Each is one runner (`docs/spec/connecting-a-runner.md`, Connecting a runner): its first heartbeat binds it to that
    machine (`machine_id`), and from then on a call with it from another machine is refused. A revoked one stays,
    refused. `name` is a label for people.
    """

    __tablename__ = "pool_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    pool: Mapped[str] = mapped_column(String(200), index=True)
    name: Mapped[str] = mapped_column(String(200))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)  # SHA-256 hex of the token
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    machine_id: Mapped[str | None] = mapped_column(String(200), nullable=True)  # None: never heartbeat yet
