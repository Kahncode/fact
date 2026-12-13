from pathlib import Path

from fact.core.held_secrets import held_from_settings
from fact.core.settings import Settings
from fact.core.settings_sections import ArtifactStoreSettings, S3Settings
from pydantic import SecretStr


def test_held_from_settings(tmp_path: Path) -> None:
    (tmp_path / "local-token").write_text("local-token-1")
    settings = Settings(
        data_dir=tmp_path,
        service_token=SecretStr("service-token-1"),
        session_secret=SecretStr("session-secret-1"),
        temporal_jwt_key=SecretStr("jwt-key-1"),
        github_app_private_key=SecretStr("app-key-1"),
        github_webhook_secret=SecretStr("webhook-secret-1"),
        database_url=SecretStr("postgresql+asyncpg://fact:p%40ss-word@db.example:5432/fact"),
        artifact_store=ArtifactStoreSettings(
            s3=S3Settings(
                endpoint_url="https://s3.example", access_key_id="id", secret_access_key=SecretStr("s3-key-1")
            )
        ),
    )
    held = held_from_settings(settings)
    assert held["GitHub App key"] == "app-key-1"
    assert held["local token"] == "local-token-1"
    expected = {"service-token-1", "session-secret-1", "jwt-key-1", "webhook-secret-1", "s3-key-1"}
    assert expected | {"p%40ss-word", "p@ss-word"} <= set(held.values())
