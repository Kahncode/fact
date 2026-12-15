"""Temporal's public frontend as the API gives it: a runner's own address wins, and `join` checks it is reachable."""

# ruff: noqa: F811 - the tests take the fixtures imported from runner_home_fakes by name

import socket
import ssl
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fact.cli import public_temporal
from fact.cli.main import app
from fact.core.settings import Settings
from fact.core.settings_sections import PublicTemporalSettings, TemporalSettings
from runner_home_fakes import API, StandInApi, api, home, service, started  # noqa: F401 - fixtures
from typer.testing import CliRunner

NAME = "temporal.example"
JOIN = ["runner", "join", "--api", API, "--pool", "acme/docker", "--token", "tok-acme", "--no-service"]


def _certificate(name: str, key: ec.EllipticCurvePrivateKey, issuer: tuple[str, ec.EllipticCurvePrivateKey]) -> bytes:
    """Return the PEM of a certificate as fact's CA signs them: nothing past the CA flag and the name."""
    now = datetime.now(UTC)
    made = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
        .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, issuer[0])]))
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
    )
    if name == issuer[0]:
        made = made.add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
    else:
        made = made.add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
    return made.sign(issuer[1], hashes.SHA256()).public_bytes(serialization.Encoding.PEM)


@pytest.fixture(scope="module")
def frontend(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[str, str]]:
    """Serve TLS on localhost with a certificate for `NAME`; its address and the PEM of the CA that signed it."""
    folder = tmp_path_factory.mktemp("tls")
    ca_key, key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    ca = _certificate("a CA", ca_key, ("a CA", ca_key))
    private = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    chain = folder / "server.pem"
    chain.write_bytes(_certificate(NAME, key, ("a CA", ca_key)) + private)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(chain)
    listener = socket.create_server(("127.0.0.1", 0))

    def serve() -> None:
        while True:
            try:
                plain, _ = listener.accept()
            except OSError:  # closed
                return
            plain.settimeout(5)
            try:
                with context.wrap_socket(plain, server_side=True) as tls:
                    tls.recv(1)
            except OSError:  # the client refused the certificate
                continue

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield f"127.0.0.1:{listener.getsockname()[1]}", ca.decode()
    listener.close()


def test_join_takes_a_machine_that_reaches_the_temporal_the_api_gives(
    home: Path,
    api: StandInApi,
    started: list[Path],
    frontend: tuple[str, str],
) -> None:
    api.temporal = {"address": frontend[0], "server_name": NAME, "ca_cert": frontend[1]}

    result = CliRunner().invoke(app, JOIN)

    assert result.exit_code == 0, result.output
    assert started == [home]


@pytest.mark.parametrize("problem", ["no listener", "another name"])
def test_join_writes_nothing_on_a_machine_that_does_not_reach_temporal(
    home: Path,
    api: StandInApi,
    started: list[Path],
    frontend: tuple[str, str],
    problem: str,
) -> None:
    address, name = frontend[0], "other.example"
    if problem == "no listener":
        with socket.create_server(("127.0.0.1", 0)) as taken:
            address, name = f"127.0.0.1:{taken.getsockname()[1]}", NAME
    api.temporal = {"address": address, "server_name": name, "ca_cert": frontend[1]}

    result = CliRunner().invoke(app, JOIN)

    assert result.exit_code == 1
    assert address in result.output
    assert not (home / "fact.yaml").exists()
    assert started == []


def test_a_runner_s_own_temporal_address_wins_over_the_api_s(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, temporal=TemporalSettings(address="mine:7233"))

    def read() -> PublicTemporalSettings:
        pytest.fail("the API was asked")

    assert public_temporal.resolved(settings, read, print) is settings


def test_a_runner_waits_for_an_api_that_is_down_to_say_where_temporal_is(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    settings = settings.model_copy(update={"temporal": TemporalSettings()})  # names no address
    answers = iter([httpx.ConnectError("down"), PublicTemporalSettings(address="temporal.example:40123")])
    waits: list[float] = []

    def read() -> PublicTemporalSettings:
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    found = public_temporal.resolved(settings, read, lambda _line: None, waits.append)

    assert waits == [settings.upgrade.poll_seconds]
    assert (found.temporal.address, found.temporal.tls, found.temporal.jwt) == ("temporal.example:40123", True, True)
