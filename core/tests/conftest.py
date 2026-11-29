"""Shared setup for the core tests."""

import sys
from pathlib import Path

import pytest
from fact.core.db import database_url
from fact.core.settings import Settings
from sqlalchemy import URL

# Test modules import shared helpers (such as `fake_github_issues`) by name; `--import-mode=importlib` adds no path.
if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))


@pytest.fixture
def db_url(tmp_path: Path, empty_postgres: str | None) -> URL:
    """Return an empty factory DB: a fresh Postgres one with `FACT_TEST_DATABASE_URL` set (root conftest), else SQLite."""
    return database_url(Settings(data_dir=tmp_path, database_url=empty_postgres))
