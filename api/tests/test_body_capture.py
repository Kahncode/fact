"""What the request log masks (`fact.api.body_capture`): names that hold a secret, and the values a 422 repeats."""

import json
from typing import Any

import pytest
from fact.api.body_capture import BodyCapture, is_secret_key, mask_secrets
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import BaseModel, Field
from starlette.datastructures import Headers
from structlog.testing import capture_logs

SECRET = "hunter2"  # noqa: S105 - a made-up password


class Login(BaseModel):
    user: str
    password: str = Field(min_length=12)


@pytest.fixture
def login(app: FastAPI) -> None:
    @app.post("/login")
    async def route(body: Login) -> dict[str, str]:
        return {"user": body.user, "accessToken": SECRET}


@pytest.mark.parametrize(
    "key",
    [
        "access_token",
        "accessToken",
        "refreshToken",
        "IDToken",
        "clientSecret",
        "userPassword",
        "pwd",
        "passphrase",
        "privateKey",
        "X-API-Key",
        "Set-Cookie",
        "X-Hub-Signature-256",
        "X-Fact-Pool-Tokens",
        "Cf-Access-Jwt-Assertion",
        "x-goog-iap-jwt-assertion",
    ],
)
def test_a_name_that_holds_a_secret_is_one_however_it_is_spelled(key: str) -> None:
    assert is_secret_key(key)


@pytest.mark.parametrize("key", ["user", "key", "author", "task_key", "content-type", "x-request-id"])
def test_an_ordinary_name_is_not_a_secret(key: str) -> None:
    assert not is_secret_key(key)


def test_token_counts_stay_readable_and_nothing_else_under_their_names() -> None:
    counts = {"input_tokens": 5, "inputTokens": 5, "tokens": {"input": 5, "cached": 1.5}}
    assert mask_secrets(counts) == counts
    masked = {"tokens": [SECRET], "input_tokens": SECRET, "nested": [{"password": {"value": SECRET}}], "token": 5}
    assert mask_secrets(masked) == {
        "tokens": ["***"],
        "input_tokens": "***",
        "nested": [{"password": "***"}],
        "token": "***",
    }


@pytest.mark.usefixtures("login")
@pytest.mark.parametrize(
    "request_args",
    [
        pytest.param({"json": {"user": "sam", "password": SECRET * 3}}, id="accepted"),
        pytest.param({"json": {"user": "sam", "password": SECRET}}, id="field refused"),
        pytest.param({"json": {"password": SECRET}}, id="another field missing"),
        pytest.param({"json": json.dumps({"password": SECRET})}, id="body sent as a JSON string"),
        pytest.param({"content": json.dumps({"password": SECRET})}, id="body without its content type"),
    ],
)
async def test_no_secret_reaches_the_request_log_and_the_client_gets_its_response_whole(
    client: AsyncClient, request_args: dict[str, Any]
) -> None:
    with capture_logs() as logs:
        response = await client.post("/login", headers={"X-Fact-Pool-Tokens": SECRET}, **request_args)
    assert SECRET in response.text
    (entry,) = [e for e in logs if e["event"] == "request_completed"]
    assert entry["http_response"]["body"]
    assert SECRET not in json.dumps(entry)


def test_a_validation_error_keeps_what_is_not_secret() -> None:
    ordinary = {"loc": ["body", "count"], "input": "x", "ctx": {"error": "e"}}
    secret = {
        "loc": ["body", "users", 0, "clientSecret"],
        "msg": "too short",
        "input": SECRET,
        "ctx": {"error": SECRET},
    }
    assert mask_secrets({"detail": [ordinary, secret]}) == {
        "detail": [ordinary, secret | {"input": "***", "ctx": "***"}],
    }


def test_json_nested_too_deeply_to_parse_is_left_out() -> None:
    deep = BodyCapture(Headers({"content-type": "application/json"}))
    deep.add(b"[" * 5000 + b"]" * 5000)
    assert deep.value() is None
