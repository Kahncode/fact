"""The fixtures the loader tests share: a temporary home repository and a `LocalRunner` cloning from it."""

from pathlib import Path

import pytest
from fact.core.settings import Settings
from fact.worker.runners import LocalRunner
from home_repo import HomeRepo


@pytest.fixture
def home(tmp_path: Path) -> HomeRepo:
    return HomeRepo(tmp_path)


@pytest.fixture
def runner(settings: Settings, home: HomeRepo) -> LocalRunner:
    return LocalRunner(settings, remote_url=lambda _name: home.bare.as_uri())
