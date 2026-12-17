"""
Temporal's public frontend, as the API gives it to an installed runner (`GET /api/v1/version`, `temporal`).

A runner joins with its pool token alone (`docs/spec/connecting-a-runner.md`, How a runner connects): where Temporal is,
the name its certificate carries and the CA that signed it are public, so the API says them and nobody copies them to
the machine. `resolved` gives the runner's settings with them, read at each start of its supervisor, so a new version's
runner reads them again. A `temporal.address` of the runner's own settings wins, and an API that gives none (a factory
on this machine) leaves them as they are. `check_reachable` is `fact runner join`'s: a machine whose network does not
let it reach Temporal is told at once, not by a runner waiting for it.
"""

import os
import socket
import ssl
import time
from collections.abc import Callable
from pathlib import Path

import httpx
from fact.cli.api_follow import VERSION_PATH
from fact.core.settings import Settings
from fact.core.settings_sections import PublicTemporalSettings, TemporalSettings
from pydantic import ValidationError

CA_FILE = "temporal-ca.pem"  # under the runner's `data_dir`: the CA certificate the API gave
CONNECT_TIMEOUT_S = 10.0


class UnreachableError(Exception):
    """Temporal's public frontend does not answer this machine."""


def read_public(http: httpx.Client) -> PublicTemporalSettings | None:
    """Ask the API for Temporal's public frontend; None when it gives none. `httpx.HTTPError` or `ValueError`."""
    response = http.get(VERSION_PATH)
    response.raise_for_status()
    found = response.json().get("temporal")
    return None if found is None else PublicTemporalSettings.model_validate(found)


def resolved(
    settings: Settings,
    read: Callable[[], PublicTemporalSettings | None],
    log: Callable[[str], None],
    sleep: Callable[[float], None] = time.sleep,
) -> Settings:
    """Return the runner's settings, connecting to the Temporal the API gives unless they name one; wait for the API."""
    if "address" in settings.temporal.model_fields_set:
        return settings
    interval = settings.upgrade.poll_seconds
    while True:
        try:
            public = read()
            break
        except (httpx.HTTPError, ValidationError, ValueError) as exc:
            log(f"cannot ask the API where Temporal is ({exc}); retrying in {interval:g} s")
            sleep(interval)
    if public is None:
        return settings
    log(f"Temporal is at {public.address}")
    found = {"address": public.address, "server_name": public.server_name, "tls": True, "jwt": True}
    found["ca_cert"] = None if public.ca_cert is None else _written(settings.data_dir / CA_FILE, public.ca_cert)
    return settings.model_copy(update={"temporal": settings.temporal.model_copy(update=found)})


def _written(path: Path, text: str) -> Path:
    """Write `text` to `path` whole (a worker may be reading the old one); return it, absolute."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.{os.getpid()}")
    partial.write_text(text, encoding="utf-8")
    partial.replace(path)
    return path.resolve()


def temporal_env(temporal: TemporalSettings) -> dict[str, str]:
    """Return the variables giving a worker this runner's Temporal connection."""
    values = {
        "ADDRESS": temporal.address,
        "TLS": str(temporal.tls).lower(),
        "JWT": str(temporal.jwt).lower(),
        "SERVER_NAME": temporal.server_name,
        "CA_CERT": None if temporal.ca_cert is None else os.fspath(temporal.ca_cert),
    }
    return {f"FACT_TEMPORAL__{name}": value for name, value in values.items() if value is not None}


def check_reachable(public: PublicTemporalSettings) -> None:
    """Open a TLS connection to Temporal's public frontend, its certificate checked; `UnreachableError` otherwise."""
    host, _, port = public.address.rpartition(":")
    host = host.strip("[]")
    try:
        context = ssl.create_default_context(cadata=public.ca_cert)
        # the workers' TLS does not ask a private CA for the extensions RFC 5280 wants, which this flag requires
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        context.set_alpn_protocols(["h2"])  # gRPC
        with (
            socket.create_connection((host, int(port)), timeout=CONNECT_TIMEOUT_S) as plain,
            context.wrap_socket(plain, server_hostname=public.server_name or host),
        ):
            return
    except OSError as exc:  # no route, refused, timed out, or a certificate that does not check (`ssl.SSLError`)
        msg = (
            f"this machine cannot reach Temporal at {public.address} ({exc}): the runner needs an outgoing TCP "
            "connection to it, so check the machine's firewall"
        )
        raise UnreachableError(msg) from exc
