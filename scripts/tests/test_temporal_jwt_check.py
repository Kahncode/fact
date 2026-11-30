"""
The test JWTs of scripts/temporal_jwt_check.py verify against the JWKS it prints.

That is how Temporal's key provider and default claim mapper read them; the checks themselves need a Temporal server.
"""

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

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
