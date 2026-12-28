"""
A runner's credential: the pool token of each pool it serves and its machine id, sent on every call it makes to the API.

`fact runner --api <url> --pool <project>/<pool> --token <pool token>` (repeatable, one token per pool; or
`runner.pools` in its `fact.yaml`, each entry naming the variable holding its token, `FACT_POOL_TOKEN_<n>` in its
`.env`) joins the hosted factory with its pool tokens alone: no service token and no GitHub App key on that machine
(`docs/spec/connecting-a-runner.md`, How a runner connects). Each call then carries `Authorization: Bearer <first
token>`, the others in `X-Fact-Pool-Tokens` (comma-separated), and `X-Fact-Machine-Id` (`--machine-id`, default the host
name), which the API checks (`fact.api.auth`). A runner always presents its pools' tokens: the factory's own credential
(the local token, the service token) is never a runner credential, and the runner routes refuse it. Never log or print a
token.

A runner hosts its projects' workflow code, so it holds none of the factory's own secrets
(`docs/spec/project-isolation.md`, Project isolation): `factory_secrets_held` names those its settings or environment
carry, and the runner refuses to start with any (`fact.worker.runner_role`); `fact dev` starts its runner without the
variables (`FACTORY_SECRET_VARS`). The App key's path, which `fact dev`'s runner reads from the checkout's `.env` beside
the factory's own processes, is dropped from its settings instead (`without_factory_secrets`): it is a path, never read
by a runner.
"""

import json
import re
import socket
from collections.abc import Mapping

from fact.core.runner_home import DATA_DIR_VAR
from fact.core.settings import CONFIG_VAR, Settings, config_file, pool_token, reads_runner_home

MACHINE_HEADER = "X-Fact-Machine-Id"
POOL_TOKENS_HEADER = "X-Fact-Pool-Tokens"  # the runner's other pools' tokens, beside its Bearer one
# in the API's answer: the pools whose tokens the call carried and are revoked (`<project>/<pool>`, comma-separated)
REVOKED_POOLS_HEADER = "X-Fact-Revoked-Pools"
API_URL_VAR = "FACT_API__URL"
RUNNER_POOLS_VAR = "FACT_RUNNER__POOLS"  # `runner.pools` as JSON, tokens resolved: how a child runner gets them
# the factory's own secrets a runner never holds: the GitHub App key (or its path) and the service token
FACTORY_SECRET_VARS = ("FACT_GITHUB_APP_PRIVATE_KEY", "FACT_GITHUB_APP_PRIVATE_KEY_PATH", "FACT_SERVICE_TOKEN")


def default_machine_id() -> str:
    """Return this host's name as a queue-name part: lowercase letters, digits and dashes."""
    name = re.sub(r"[^a-z0-9]+", "-", socket.gethostname().lower()).strip("-")
    return name or "machine"


def pool_tokens(settings: Settings) -> list[str]:
    """Return the pool token of each pool the runner serves, in its order (`runner.pools`), those it has."""
    tokens = [pool_token(entry) for entry in settings.runner.pools]
    return [token.get_secret_value() for token in tokens if token is not None]


NO_POOL = (
    "this runner serves no pool: enroll it with a pool token of each pool it serves (`fact runner join`, or "
    "`fact runner --pool <project>/<pool> --token <pool token>`; a token is made in the project's Settings, Runners)"
)


def token_problem(settings: Settings) -> str:
    """Why the runner's pools cannot be served with their credentials ("" when they can): each has its pool token."""
    missing = [entry.pool for entry in settings.runner.pools if pool_token(entry) is None]
    if missing:
        return (
            f"runner pools {', '.join(missing)} have no pool token: a runner has one for each pool it serves "
            "(`--token`, or the variable its `token_env` names)"
        )
    return ""


def runner_headers(settings: Settings, machine_id: str | None = None) -> dict[str, str]:
    """Return the headers of a runner's calls: its pool tokens and machine id (no Authorization without a token)."""
    tokens = pool_tokens(settings)
    headers = {MACHINE_HEADER: machine_id or default_machine_id()}
    if not tokens:
        return headers
    headers["Authorization"] = f"Bearer {tokens[0]}"
    if len(tokens) > 1:
        headers[POOL_TOKENS_HEADER] = ",".join(tokens[1:])
    return headers


def serves_a_pool(headers: Mapping[str, str]) -> bool:
    """Whether a runner's `headers` (`runner_headers`) carry a pool token: without one, the API refuses its calls."""
    return "Authorization" in headers


def revoked_pools(headers: Mapping[str, str]) -> list[str]:
    """Return the pools an answer's `headers` name as those of revoked tokens of the call (`REVOKED_POOLS_HEADER`)."""
    return [pool for pool in headers.get(REVOKED_POOLS_HEADER, "").split(",") if pool]


def runner_env(settings: Settings) -> dict[str, str]:
    """
    Return the variables that give a runner process started by this one the same API, pools and credentials.

    A followed version's runner runs from its own pin, whose `fact.yaml` and `.env` may differ: it gets them from
    here, each pool's token resolved, in the environment only (never on a command line), with how it runs the pool and
    its limits, so the followed version runs it the same. The machine's slots go as its `--slots` (`fact.cli.runner`).

    A runner whose pools are the runner home's (`fact runner join`; none given on its command line) passes the home
    instead (`FACT_CONFIG`, `FACT_DATA_DIR`): each process reads its `fact.yaml` and `.env` itself, and again every
    minute, so a pool joined or left reaches it without a restart.
    """
    env = {API_URL_VAR: settings.api_url}
    if reads_runner_home() and all(entry.token is None for entry in settings.runner.pools):
        return {**env, CONFIG_VAR: str(config_file().resolve()), DATA_DIR_VAR: str(settings.data_dir)}
    if settings.runner.pools:
        entries = []
        for entry in settings.runner.pools:
            token = pool_token(entry)
            item = entry.env_entry()
            if token is not None:
                item["token"] = token.get_secret_value()
            entries.append(item)
        env[RUNNER_POOLS_VAR] = json.dumps(entries)
    return env


def factory_secrets_held(settings: Settings, environ: Mapping[str, str]) -> list[str]:
    """Return the factory secrets a runner's settings or environment carry, by name (never a value); [] when none."""
    held = [name for name in FACTORY_SECRET_VARS if environ.get(name, "").strip()]
    if settings.github_app_private_key is not None:
        held.append("github_app_private_key")
    if settings.service_token is not None:
        held.append("service_token")
    return held


def without_factory_secrets(settings: Settings) -> Settings:
    """Return the runner's settings without the App key's path (`fact dev`'s runner reads the checkout's `.env`)."""
    return settings.model_copy(update={"github_app_private_key_path": None})
