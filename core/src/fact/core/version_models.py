"""
ORM model of the factory versions the API has run (`fact.api.factory_versions`), apart from `fact.core.models`.

The API records its own version at each start: a new factory SHA becomes current and the one before stops being
current then. When a version stopped being current is kept here, with the version, not on a worker's disk: the drain
limit counts from it (`docs/spec/19-cloud.md`, Upgrades), and a control worker restarted on an empty disk finds it again.
"""

from datetime import datetime

from fact.core.db import Base
from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column


class FactoryVersion(Base):
    __tablename__ = "factory_versions"

    factory_sha: Mapped[str] = mapped_column(String(40), primary_key=True)
    fact_version: Mapped[str] = mapped_column(String(32))
    current_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # when the API first ran it
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # None: current
