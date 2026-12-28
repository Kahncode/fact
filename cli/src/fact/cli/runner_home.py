"""The runner home as the settings of this process and of those it starts."""

import os
from pathlib import Path

from fact.core.runner_home import DATA_DIR_VAR
from fact.core.runner_home_files import CONFIG
from fact.core.settings import CONFIG_VAR, reset_settings


def use_home(folder: Path) -> None:
    """Make this process's settings, and those of the processes it starts, the runner home's."""
    os.environ[CONFIG_VAR] = str(folder / CONFIG)
    os.environ[DATA_DIR_VAR] = str(folder)
    reset_settings()
