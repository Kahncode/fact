"""
Run Alembic migrations from code (the API at its start, and tests).

`python -m fact.core.migrate` migrates the settings' factory DB to head and exits: the hosted API's pre-deploy command
(`.railway/railway.py`), so a deploy whose migration fails never starts.
"""

from pathlib import Path

from alembic import command
from alembic.config import Config
from fact.core.db import database_url, render
from fact.core.logging import configure_logging, get_logger
from fact.core.settings import get_settings
from sqlalchemy import URL

# core/src/fact/core/migrate.py -> core/
CORE_DIR = Path(__file__).resolve().parents[3]
ALEMBIC_INI = CORE_DIR / "alembic.ini"


def alembic_config(url: URL | str) -> Config:
    config = Config(str(ALEMBIC_INI))
    config.attributes["configure_logging"] = False  # keep the process logging set up by fact.core.logging
    config.set_main_option("script_location", str(CORE_DIR / "migrations"))
    config.set_main_option("sqlalchemy.url", render(url).replace("%", "%%"))
    return config


def upgrade(url: URL | str, revision: str = "head") -> None:
    """
    Run `alembic upgrade <revision>` against `url`.

    Synchronous: the async `env.py` starts its own event loop, so don't call this from a running loop.
    """
    command.upgrade(alembic_config(url), revision)


def main() -> None:
    settings = get_settings()
    configure_logging(settings.env, settings.effective_log_level, gcp=settings.log_gcp)
    url = database_url(settings)
    upgrade(url)
    get_logger("fact.core.migrate").info("migrated", database=url.get_backend_name())


if __name__ == "__main__":
    main()
