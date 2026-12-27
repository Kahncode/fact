"""
The secrets a runner's pool supplies to harness and `Script` commands (`docs/spec/harnesses.md`, Harnesses: Secrets).

A harness value, or a `Script`'s `env`, references each secret by name (`fact.sdk.secret`); the runner fills it when it starts that command,
from the environment its pool supplies: on your own machine (`local`, `docker`) the pool's env file
(`pools/<project>.<pool>.env` beside `fact.yaml`) over the runner's shared `.env` over its process environment, read
again at each use (`fact.core.runner_home`), the project's Actions secrets on GitHub runners (the runner workflow passes them as JSON in `FACT_SECRETS`,
`${{ toJSON(secrets) }}`, which the job reads once and removes from its environment so no subprocess inherits it).
fact stores none. A value goes to the command whose step references it and nowhere else: never into a Temporal payload,
and the step's log and transcripts are scrubbed of it (`fact.core.secrets.scrub_held`). A name the runner cannot supply
never refuses a project version: its step ends a runner configuration error (`fact.sdk.runner_configuration`), and the
runner's heartbeat says how each harness the machine runs signs in (`sign_ins_held`).

A harness declares the ways it can sign in (`Harness.sign_ins`): the first the machine holds is used, never another when
it fails. One may be a login file of the runner home (`fact.core.runner_home.held_login`), which no variable carries:
the session is told where it is (`fact.worker.harness_logins`).
"""

import json
import os
from collections.abc import Callable, Iterable, Mapping, MutableMapping, Sequence
from functools import partial
from pathlib import Path

from fact.core.capacity import SignIn
from fact.core.harness_spec import Harness, LoginFile, Secret
from fact.core.runner_home import held_login
from fact.core.settings import dotenv_values_here, pool_dotenv_values
from fact.sdk.base import FactWorkflow
from fact.sdk.check_workflows import workflow_scripts
from fact.sdk.harnesses import CLAUDE_CODE_TOKEN, PI_PROVIDER_KEYS, claude_code, codex, secret
from fact.sdk.interactive import Interactive
from fact.sdk.runner_configuration import MissingSecretError
from fact.sdk.stages import declarations

type Logins = Callable[[str], Path | None]  # the login file the machine holds, by its path in the runner home

JOB_SECRETS_VAR = "FACT_SECRETS"  # pragma: allowlist secret
# each harness fact ships and what it can sign in with, the preferred first; Pi with any provider's key
SHIPPED_SIGN_INS: dict[str, tuple[Secret | LoginFile, ...]] = {
    "claude-code": claude_code().sign_ins,
    "codex": codex().sign_ins,
    "pi": tuple(secret(key) for key in PI_PROVIDER_KEYS.values()),
}


def runner_secrets(pool: str | None = None) -> dict[str, str]:
    """
    Return what a runner on its own machine supplies to `pool`'s harnesses and scripts, read now.

    Its environment, the shared `.env` (beside `fact.yaml`) over it, and the pool's own env file over both
    (`pools/<project>.<pool>.env`), so a key there wins for that pool alone (such as another Claude account).
    """
    return {**os.environ, **dotenv_values_here(), **(pool_dotenv_values(pool) if pool else {})}


def job_secrets(environ: MutableMapping[str, str]) -> dict[str, str]:
    """Take the project's Actions secrets out of `environ` (`FACT_SECRETS`, a JSON object); none when unset or bad."""
    raw = environ.pop(JOB_SECRETS_VAR, "")
    try:
        parsed = json.loads(raw) if raw else {}
    except ValueError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {str(k): str(v) for k, v in parsed.items() if isinstance(v, str)}


MACHINE_LOGINS: Logins = partial(held_login, None)


def _sign_in(
    sign_ins: Sequence[Secret | LoginFile], secrets: Mapping[str, str], logins: Logins
) -> Secret | LoginFile | None:
    """Return the first of a harness's sign-ins that is there; None: none is, or it declares none."""
    for way in sign_ins:
        if logins(way.login_file) if isinstance(way, LoginFile) else secrets.get(way.secret):
            return way
    return None


def login_used(harness: Harness, secrets: Mapping[str, str], logins: Logins = MACHINE_LOGINS) -> Path | None:
    """Return the login file that signs the harness in; None: a secret does, or nothing."""
    used = _sign_in(harness.sign_ins, secrets, logins)
    return logins(used.login_file) if isinstance(used, LoginFile) else None


def missing_references(environment: Mapping[str, str | Secret], secrets: Mapping[str, str]) -> set[str]:
    """Return the names of the secrets `environment` references that `secrets` lacks, an empty one included."""
    return {v.secret for v in environment.values() if isinstance(v, Secret) and not secrets.get(v.secret)}


def missing_secrets(harness: Harness, secrets: Mapping[str, str], logins: Logins = MACHINE_LOGINS) -> list[str]:
    """Return the names the harness lacks, sorted; empty: it can sign in. Without any sign-in, its first secret's."""
    missing = missing_references(harness.environment, secrets)
    if harness.sign_ins and _sign_in(harness.sign_ins, secrets, logins) is None:
        secret_names = [s.secret for s in harness.sign_ins if isinstance(s, Secret)]
        login_files = [str(s.login_file) for s in harness.sign_ins if isinstance(s, LoginFile)]
        missing.add([*secret_names, *login_files][0])
    return sorted(missing)


def _filled(
    environment: Mapping[str, str | Secret], secrets: Mapping[str, str]
) -> tuple[dict[str, str], dict[str, str]]:
    """Return `environment` with each secret filled in, and the secrets it holds by name; none may be missing."""
    env = {name: secrets[v.secret] if isinstance(v, Secret) else v for name, v in environment.items()}
    return env, {v.secret: secrets[v.secret] for v in environment.values() if isinstance(v, Secret)}


def fill_script(
    environment: Mapping[str, str | Secret], secrets: Mapping[str, str], stage_id: str
) -> tuple[dict[str, str], dict[str, str]]:
    """Return a `Script`'s `env` with each secret filled in, and the secrets it holds by name (to scrub)."""
    if missing := missing_references(environment, secrets):
        raise MissingSecretError(missing, f"step {stage_id}")
    return _filled(environment, secrets)


def fill(
    harness: Harness, secrets: Mapping[str, str], logins: Logins = MACHINE_LOGINS
) -> tuple[dict[str, str], dict[str, str]]:
    """
    Return the harness's environment with each secret filled in, and the secrets it holds by name (to scrub).

    Of its sign-ins it gets the first the machine holds. The variables of the others are empty, so one a command
    inherits from the runner's own environment (`local`) never wins over it.
    """
    if missing := missing_secrets(harness, secrets, logins):
        raise MissingSecretError(missing, f"harness {harness.name}")
    env, held = _filled(harness.environment, secrets)
    used = _sign_in(harness.sign_ins, secrets, logins)
    for way in harness.sign_ins:
        if isinstance(way, Secret):
            env[way.secret] = secrets[way.secret] if way == used else ""
    if isinstance(used, Secret):
        held[used.secret] = env[used.secret]
    return env, held


def missing_choice_secrets(
    workflows: Sequence[type[FactWorkflow]], secrets: Mapping[str, str], logins: Logins = MACHINE_LOGINS
) -> list[str]:
    """Return the secret names the version's chat choices need and the machine lacks, sorted; names only."""
    chats = [step for cls in workflows for step in declarations(cls) if isinstance(step, Interactive)]
    return sorted({n for chat in chats for h in chat.choices.values() for n in missing_secrets(h, secrets, logins)})


def missing_script_secrets(workflows: Iterable[type[FactWorkflow]], secrets: Mapping[str, str]) -> list[str]:
    """Return the secret names the workflows' `Script` steps need and the machine lacks, sorted; names only."""
    scripts = [script for cls in workflows for script in workflow_scripts(cls)]
    return sorted({name for script in scripts for name in missing_references(script.env, secrets)})


def sign_ins_held(harnesses: Sequence[str] | None, pool: str) -> dict[str, SignIn]:
    """
    Return how each of the machine's `harnesses` signs in for `pool`, by name, read now; never a value.

    None (a machine never asked which it runs): each harness fact ships that can sign in.
    """
    held, logins = runner_secrets(pool), partial(held_login, pool)
    found: dict[str, SignIn] = {}
    for name, sign_ins in SHIPPED_SIGN_INS.items():
        if harnesses is not None and name not in harnesses:
            continue
        way = _sign_in(sign_ins, held, logins)
        if way is not None:
            subscription = isinstance(way, LoginFile) or way.secret == CLAUDE_CODE_TOKEN
            found[name] = "subscription" if subscription else "api key"
        elif harnesses is not None:
            found[name] = "missing"
    return found
