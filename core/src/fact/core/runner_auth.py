"""
A runner's credential: its pool token and its machine id, sent on every call it makes to the API.

`fact runner --api <url> --token <pool token>` (or `FACT_API__URL` and `FACT_POOL_TOKEN`, so a `.env` can hold them)
joins the hosted factory with the pool token alone: no service token and no GitHub App key on that machine
(`docs/spec/19-cloud.md`, How a runner connects). Each call then carries `Authorization: Bearer <pool token>` and
`X-Fact-Machine-Id` (`--machine-id`, default the host name), which the API checks (`fact.api.auth`). Without a pool
token a runner sends the factory's own credential, as every other client does (`fact.core.local_auth.auth_headers`):
locally `fact dev`'s token. Never log or print the token.
"""

import re
import socket

from fact.core.local_auth import auth_headers
from fact.core.settings import Settings

MACHINE_HEADER = "X-Fact-Machine-Id"
API_URL_VAR = "FACT_API__URL"
POOL_TOKEN_VAR = "FACT_POOL_TOKEN"  # noqa: S105 (its variable's name)


def default_machine_id() -> str:
    """Return this host's name as a queue-name part: lowercase letters, digits and dashes."""
    name = re.sub(r"[^a-z0-9]+", "-", socket.gethostname().lower()).strip("-")
    return name or "machine"


def runner_headers(settings: Settings, machine_id: str | None = None) -> dict[str, str]:
    """Return the headers of a runner's calls: its pool token and machine id, else the factory's credential."""
    if settings.pool_token is None:
        return auth_headers(settings)
    token = settings.pool_token.get_secret_value()
    return {"Authorization": f"Bearer {token}", MACHINE_HEADER: machine_id or default_machine_id()}


def runner_env(settings: Settings) -> dict[str, str]:
    """
    Return the variables that give a runner process started by this one the same API and credential.

    A followed version's runner runs from its own pin, whose `.env` may differ: it gets them from here.
    """
    env = {API_URL_VAR: settings.api_url}
    if settings.pool_token is not None:
        env[POOL_TOKEN_VAR] = settings.pool_token.get_secret_value()
    return env
