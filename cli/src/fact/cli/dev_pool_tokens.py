"""
`fact dev`'s pool tokens: the runner it starts serves the factory's own pools with tokens `fact dev` made (dev only).

The factory's own credential is never a runner credential (`docs/spec/runner-pools.md`, A runner decides how it runs a
pool), so at each start of its runner `fact dev` gives it a pool token of each of the factory's pools (`pools` in
`fact.yaml`, keyed `_factory/<name>`; a `github` one has no runner), with `fact.yaml`'s `runner.pools` entry for each
(else a default one, `docker`), which replaces any token that entry had. The runner serves those and the project pools
`runner.pools` names with their tokens, nothing else: a project's pool, fact's own `fact/docker` included, needs a
runner enrolled with its token.

The tokens are kept in `<data_dir>/dev-pool-tokens.json` and reused across starts, so they do not pile up in the
factory's list; one the API no longer takes (revoked, a database reset, bound to another machine) is replaced by a new
one, made with `fact dev`'s own credential (`POST /api/v1/pools/_factory/<pool>/tokens`). Until the API answers, the
runner is not started (`fact.cli.processes.ChildSpec.prepare`). Nothing of this runs outside `fact dev`.
"""

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.local_auth import auth_headers
from fact.core.pools import pool_key
from fact.core.runner_auth import MACHINE_HEADER, default_machine_id, runner_env
from fact.core.runner_settings import RunnerPool
from fact.core.settings import Settings
from pydantic import SecretStr

TOKENS_FILE = "dev-pool-tokens.json"  # under `data_dir`: `{"_factory/<pool>": "<token>"}`
RUNNER_NAME = "fact dev"  # the name of the tokens it makes, as the factory lists them
HTTP_TIMEOUT_S = 10.0
API = "/api/v1"
REFUSED = frozenset({401, 403})  # the API no longer takes the token: revoked, unknown or bound to another machine


class TokenError(Exception):
    """The API did not make a pool token: `fact dev` tries again before it starts the runner."""


def factory_pools(settings: Settings) -> list[str]:
    """Return the keys of the factory's own pools a runner serves: every one but `github` ones."""
    return [pool_key(FACTORY_PROJECT, p.name) for p in settings.pools if p.runner_workflow is None]


def with_factory_pools(settings: Settings, tokens: dict[str, str]) -> Settings:
    """
    Return `settings` whose `runner.pools` serve the factory's pools with `tokens`, by key.

    Each keeps its `runner.pools` entry (how it is run, its slots) with its token replaced; one without an entry gets a
    default one. The other entries stay as they are, in their order, before them.
    """
    entries = [e for e in settings.runner.pools if e.pool not in tokens]
    for key, token in tokens.items():
        entry = settings.runner.entry(key) or RunnerPool(pool=key)
        entries.append(entry.model_copy(update={"token": SecretStr(token), "token_env": None}))
    runner = settings.runner.model_copy(update={"pools": entries})
    return settings.model_copy(update={"runner": runner})


class DevPoolTokens:
    """The factory's pool tokens `fact dev` keeps for its runner, and the variables that give them to it."""

    def __init__(
        self,
        settings: Settings,
        log: Callable[[str], None] = lambda _line: None,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._settings, self._log, self._transport = settings, log, transport
        self.path: Path = settings.data_dir / TOKENS_FILE
        self._said = ""  # the last problem logged, so a wait for the API is said once

    def runner_env(self) -> dict[str, str] | None:
        """Return the variables giving `fact dev`'s runner its pools and tokens; None while the API cannot make them."""
        try:
            with httpx.Client(
                base_url=self._settings.api_url, timeout=HTTP_TIMEOUT_S, transport=self._transport
            ) as http:
                tokens = {key: self._token(http, key) for key in factory_pools(self._settings)}
        except (httpx.HTTPError, TokenError) as exc:
            self._say(f"runner waits for the factory's pool tokens: {exc}")
            return None
        self._said = ""
        return runner_env(with_factory_pools(self._settings, tokens))

    def _say(self, line: str) -> None:
        if line != self._said:
            self._log(line)
            self._said = line

    def _token(self, http: httpx.Client, key: str) -> str:
        """Return the kept token of `key` while the API takes it, else a new one, kept from then on."""
        kept = self._read()
        if (token := kept.get(key)) and self._accepted(http, token):
            return token
        token = self._make(http, key)
        self._write({**self._read(), key: token})
        self._log(f"made a pool token of {key} for its runner")
        return token

    def _accepted(self, http: httpx.Client, token: str) -> bool:
        """Whether the API takes `token` as a runner's credential (`GET /api/v1/runner/projects`)."""
        headers = {"Authorization": f"Bearer {token}", MACHINE_HEADER: default_machine_id()}
        response = http.get(f"{API}/runner/projects", headers=headers)
        if response.status_code in REFUSED:
            return False
        response.raise_for_status()
        return True

    def _make(self, http: httpx.Client, key: str) -> str:
        """Make a token of the factory's pool `key` with `fact dev`'s own credential (a factory admin)."""
        project, _, pool = key.partition("/")
        response = http.post(
            f"{API}/pools/{project}/{pool}/tokens", json={"name": RUNNER_NAME}, headers=auth_headers(self._settings)
        )
        if response.is_error:
            msg = f"the API answered {response.status_code} making a token of {key}: {response.text[:200]}"
            raise TokenError(msg)
        token = response.json().get("token")
        if not isinstance(token, str) or not token:
            msg = f"the API made no token of {key}"
            raise TokenError(msg)
        return token

    def _read(self) -> dict[str, str]:
        try:
            data: Any = json.loads(self.path.read_text(encoding="utf-8"))
        except OSError, ValueError:
            return {}
        return (
            {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}
            if isinstance(data, dict)
            else {}
        )

    def _write(self, tokens: dict[str, str]) -> None:
        """Write the tokens through a temporary file only its owner reads (POSIX), so no half file is ever read."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f".{self.path.name}.tmp")
        temporary.write_text(json.dumps(tokens, indent=2), encoding="utf-8")
        if os.name == "posix":
            temporary.chmod(0o600)
        temporary.replace(self.path)
