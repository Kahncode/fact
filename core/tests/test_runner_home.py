"""The runner home (`fact.core.runner_home`): where an installed `fact` reads its settings and keeps its data."""

from pathlib import Path

import pytest
from fact.core import settings as settings_module
from fact.core.runner_home import DATA_DIR_VAR, platform_data_dir, runner_home
from fact.core.settings import CONFIG_VAR, Settings, config_file


def test_an_installed_fact_reads_the_runner_homes_settings_and_keeps_its_data_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings_module, "REPO_ROOT", tmp_path / "site-packages")  # no checkout's fact.yaml
    monkeypatch.delenv(CONFIG_VAR, raising=False)
    monkeypatch.delenv(DATA_DIR_VAR, raising=False)
    assert runner_home() == platform_data_dir()
    assert config_file() == platform_data_dir() / "fact.yaml"

    home = tmp_path / "home"  # `FACT_DATA_DIR` overrides the platform's folder
    home.mkdir()
    (home / "fact.yaml").write_text("api:\n  url: https://app.example\n", encoding="utf-8")
    monkeypatch.setenv(DATA_DIR_VAR, str(home))
    assert config_file() == home / "fact.yaml"
    read = Settings()
    assert (read.api_url, read.data_dir) == ("https://app.example", home)
