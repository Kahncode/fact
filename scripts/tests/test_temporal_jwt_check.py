"""
The test JWTs of scripts/temporal_jwt_check.py verify against the JWKS it prints.

That is how Temporal's key provider and default claim mapper read them; the checks themselves need a Temporal server.
"""

import argparse
import asyncio
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Self

import jwt
import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "temporal_jwt_check.py"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("temporal_jwt_check", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # its workflow class is defined by module name
    spec.loader.exec_module(module)
    return module


check = load_script()


def test_token_verifies_against_the_printed_jwks_of_the_same_key_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    key_file = tmp_path / "key.pem"
    assert check.main(["--key", str(key_file), "jwks"]) == 0
    printed = json.loads(capsys.readouterr().out)

    token = check.token(check.load_key(key_file), ["default:worker"])  # a later run reads the same key

    (published,) = printed["keys"]
    assert jwt.get_unverified_header(token)["kid"] == published["kid"]
    public = jwt.algorithms.RSAAlgorithm.from_jwk(json.dumps(published))
    claims = jwt.decode(token, public, algorithms=[published["alg"]])
    assert claims["permissions"] == ["default:worker"]
    assert claims["exp"] > claims["iat"]


REFUSAL = "Worker validation failed, details: PermissionDenied"


class RefusedWorker:
    """A worker whose start fails as the SDK's does when the server refuses its JWT."""

    def __init__(self, *_args: object, **_kwargs: object) -> None:
        pass

    async def __aenter__(self) -> Self:
        """Fail as a refused namespace check or first poll does."""
        raise RuntimeError(REFUSAL)

    async def __aexit__(self, *_exc: object) -> None:
        """Nothing to stop."""


def test_worker_refused_at_start_reports_fail_and_carries_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(check, "Worker", RefusedWorker)
    checker = check.Checker(argparse.Namespace(key=tmp_path / "key.pem", namespace="default"))

    asyncio.run(checker.activity_through_worker_jwt(object(), object()))

    expected = "FAIL  worker JWT: activity completed  (a worker failed: Worker validation failed)\n"
    assert capsys.readouterr().out == expected
    assert checker.failures == 1
