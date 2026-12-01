"""The usage key of a Claude token: the account it belongs to, so two accounts' windows never mix."""

import json
import urllib.error
from pathlib import Path
from typing import Any, Self

import pytest
from fact.core.claude_account import cli_account_uuid, token_account, token_key

PROFILES = {
    "token-a": "0B7C3E2A-1111-4222-8333-944455556666",
    "token-a-refreshed": "0B7C3E2A-1111-4222-8333-944455556666",
    "token-b": "9f8e7d6c-1111-4222-8333-944455556666",
}


class _Response:
    def __init__(self, body: bytes) -> None:
        self.body = body

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def read(self) -> bytes:
        return self.body


@pytest.fixture(autouse=True)
def _profile(monkeypatch: pytest.MonkeyPatch) -> None:
    """Answer as the OAuth profile: the account of each known token; a `setup-token` token lacks the scope (403)."""

    def fake(request: Any, timeout: float) -> _Response:  # noqa: ARG001, ANN401
        token = request.get_header("Authorization").removeprefix("Bearer ")
        if token not in PROFILES:
            raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, None)  # type: ignore[arg-type]
        return _Response(json.dumps({"account": {"uuid": PROFILES[token], "email": "x@example.com"}}).encode())

    monkeypatch.setattr("urllib.request.urlopen", fake)


def test_tokens_of_one_account_share_a_key_and_two_accounts_do_not() -> None:
    a, refreshed, b = (token_account(t) for t in ("token-a", "token-a-refreshed", "token-b"))
    assert a == refreshed == ("claude-0b7c3e2a-1111-4222-8333-944455556666", True)
    assert b == ("claude-9f8e7d6c-1111-4222-8333-944455556666", True)


def test_a_token_without_the_profile_scope_keys_by_its_hash_and_cannot_read() -> None:
    key, can_read = token_account("setup-token-1")
    assert (key, can_read) == (token_key("setup-token-1"), False)
    assert key != token_key("setup-token-2")
    assert "setup-token" not in key
    assert len(key) <= 50  # noqa: PLR2004 - the usage account's column


def test_the_cli_login_names_its_account_in_its_config(tmp_path: Path) -> None:
    assert cli_account_uuid(tmp_path) is None
    (tmp_path / ".claude.json").write_text(json.dumps({"oauthAccount": {"accountUuid": "abc-123"}}), encoding="utf-8")
    assert cli_account_uuid(tmp_path) == "abc-123"
