import pytest
from fact.core.scrub import MARKER, Scrubber, secrets_from_settings
from fact.core.settings import ArtifactStoreSettings, S3Settings, Settings
from pydantic import SecretStr

# Samples are built from parts so no scanner mistakes this file for a leak
_BODY = "Zx9Qw3Er7Ty1Ui5Op2As6Df0Gh4Jk8Lm3Nb7Vc"  # pragma: allowlist secret (a made-up sample)
_PEM = "\n".join(
    [
        "-----BEGIN " + "RSA PRIVATE KEY-----",
        "MIIEowIBAAKCAQEA" + _BODY,
        _BODY + "Qq1Ww2Ee3Rr4",
        "-----END " + "RSA PRIVATE KEY-----",
    ]
)


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("token ghp_" + _BODY, f"token {MARKER}"),
        ("gho_" + _BODY + " done", f"{MARKER} done"),
        ("GH_TOKEN=ghs_" + _BODY, f"GH_TOKEN={MARKER}"),
        ("github_pat_11ABCDEFG0" + _BODY + "_xyz", MARKER),
        ("key=sk-ant-" + "api03-" + _BODY + "-AA", f"key={MARKER}"),
        ("aws AKIA" + "IOSFODNN7EXAMPLE x", f"aws {MARKER} x"),
        ("xox" + "b-1234567890-0987654321-" + _BODY, MARKER),
        ("xox" + "p-1234567890-" + _BODY, MARKER),
        ("Authorization: Bearer eyJhbGciOi.payload.sig", f"Authorization: Bearer {MARKER}"),
        ('{"authorization": "Bearer abc123def456"}', f'{{"authorization": "Bearer {MARKER}"}}'),
        # a whole PEM escaped on one JSON line
        ('{"out": "' + _PEM.replace("\n", "\\n") + '"}', f'{{"out": "{MARKER}"}}'),
        # left as written
        ("commit 3f786850e387550fdab836ed7e6dc881de23001b", None),
        ("run 123e4567-e89b-12d3-a456-426614174000 started", None),
        ("sha256 e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855", None),
        ("The agent pushed its branch and opened a PR for review.", None),
        ("Authorization headers are covered in the docs", None),
    ],
)
def test_patterns(line: str, expected: str | None) -> None:
    assert Scrubber().scrub_line(line) == (line if expected is None else expected)


def test_exact_secrets_anywhere_in_a_line_and_short_ones_never() -> None:
    scrubber = Scrubber(["s3cr3t-value-42", "short"])
    line = "a=s3cr3t-value-42;b=xs3cr3t-value-42x short"
    assert scrubber.scrub_line(line) == f"a={MARKER};b=x{MARKER}x short"


def test_pem_block_spanning_lines_is_scrubbed_whole() -> None:
    text = f"before\n{_PEM}\nafter"
    assert Scrubber().scrub_text(text) == f"before\n{MARKER}\nafter"


def test_multiline_secret_lines_are_scrubbed_one_by_one() -> None:
    scrubber = Scrubber([_PEM])
    assert [scrubber.scrub_line(line) for line in _PEM.splitlines()[1:3]] == [MARKER, MARKER]


def test_secrets_from_settings() -> None:
    settings = Settings(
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
    secrets = set(secrets_from_settings(settings))
    expected = {"service-token-1", "session-secret-1", "jwt-key-1", "app-key-1", "webhook-secret-1", "s3-key-1"}
    assert expected | {"p%40ss-word", "p@ss-word"} <= secrets
