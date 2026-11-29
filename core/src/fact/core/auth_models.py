"""ORM model of the local sign-in codes (`fact.api.auth.sign_in`), apart from `fact.core.models` for its size."""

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
