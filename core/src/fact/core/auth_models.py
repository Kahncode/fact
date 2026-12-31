"""ORM models of auth (`fact.api.auth`): the local sign-in codes, the pool tokens, the API tokens and who wrote in a chat, apart from `fact.core.models`."""

from datetime import datetime

from fact.core.db import Base
from fact.core.model_columns import UTCDateTime
from sqlalchemy import Boolean, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column


class SignInCode(Base):
    """A one-time code `fact dev`'s sign-in URL carries: stored hashed, used once, valid until `expires_at`."""

    __tablename__ = "sign_in_codes"

    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)  # SHA-256 hex of the code
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime())
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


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
    created_at: Mapped[datetime] = mapped_column(UTCDateTime())
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    machine_id: Mapped[str | None] = mapped_column(String(200), nullable=True)  # None: never heartbeat yet


class ApiToken(Base):
    """
    A person's API token (`fact.api.auth.api_tokens`): a program calls the API as them with it, stored hashed.

    `write` lets it do more than read, `admin` carries its person's admin rights (`docs/spec/access.md`, API tokens).
    It ends at `expires_at`; a revoked one stays, refused, and is listed no more.

    With `run_id` it is a chat's (`fact.api.auth.chat_tokens`): made by fact for its person in that run, it asks them
    before it writes or reaches another project than the run's, ends with the run and is never listed.
    """

    __tablename__ = "api_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.id"), index=True)  # a chat's; None: the person made it
    name: Mapped[str] = mapped_column(String(200))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)  # SHA-256 hex of the token
    write: Mapped[bool] = mapped_column(Boolean)
    admin: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime())
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime())
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class ChatWriter(Base):
    """
    A person who wrote in an open chat's run: whose token its runner may ask for (`fact.api.auth.chat_tokens`).

    Recorded by the API before the workflow gets the message, since the turn that answers it asks at once. Never read
    from the conversation, which the project's runner writes.
    """

    __tablename__ = "chat_writers"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
