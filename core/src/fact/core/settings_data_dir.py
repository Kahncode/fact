"""The data folder alone, read from the same files and variables as `Settings`, whatever else they hold."""

from pathlib import Path

from fact.core.settings import Settings, _default_data_dir
from pydantic import Field
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource


class _DataDir(BaseSettings):
    model_config = Settings.model_config

    data_dir: Path = Field(default_factory=_default_data_dir)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return Settings.settings_customise_sources(
            settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings
        )


def read_data_dir() -> Path:
    """
    Return `data_dir` without validating any other setting.

    For what must work with settings this version refuses: `fact shutdown` stops a factory whose `.env` is out of date.
    """
    return _DataDir().data_dir.expanduser()
