"""
The secrets a runner's pool supplies to harness commands (`docs/spec/harnesses.md`, Harnesses: Secrets).

A harness value references each secret by name (`fact.sdk.secret`); the runner fills it when it starts that command,
from the environment its pool supplies: on your own machine (`local`, `docker`) the pool's env file
(`pools/<project>.<pool>.env` beside `fact.yaml`) over the runner's shared `.env` over its process environment, read
again at each use (`fact.core.runner_home`), the project's Actions secrets on GitHub runners (the runner workflow passes them as JSON in `FACT_SECRETS`,
`${{ toJSON(secrets) }}`, which the job reads once and removes from its environment so no subprocess inherits it).
fact stores none. A value goes to the command whose step references it and nowhere else: never into a Temporal payload,
and the step's log and transcripts are scrubbed of it (`fact.core.secrets.scrub_held`). A name the runner cannot supply
never refuses a project version: its step ends a runner configuration error (`fact.sdk.runner_configuration`), and the
runner's heartbeat names the ones it lacks (`lacking`).
"""

import json
import os
from collections.abc import Iterable, Mapping, MutableMapping, Sequence

from fact.core.harness_spec import Harness, Secret
from fact.core.settings import dotenv_values_here, pool_dotenv_values
from fact.sdk import check
from fact.sdk.base import FactWorkflow
from fact.sdk.runner_configuration import MissingSecretError
from fact.worker.version_choices import version_choices

JOB_SECRETS_VAR = "FACT_SECRETS"  # pragma: allowlist secret


def runner_secrets(pool: str | None = None) -> dict[str, str]:
    """
    Return what a runner on its own machine supplies to `pool`'s harnesses, read now.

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


def fill(harness: Harness, secrets: Mapping[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    """Return the harness's environment with each secret filled in, and the secrets it holds by name (to scrub)."""
    if missing := sorted(n for n in harness.secret_names() if not secrets.get(n)):
        raise MissingSecretError(missing, f"harness {harness.name}")
    env: dict[str, str] = {}
    held: dict[str, str] = {}
    for name, value in harness.environment.items():
        if isinstance(value, Secret):
            env[name] = secrets[value.secret]
            held[value.secret] = env[name]
        else:
            env[name] = value
    return env, held


def missing_choice_secrets(workflows: Sequence[type[FactWorkflow]], secrets: Mapping[str, str]) -> list[str]:
    """Return the secret names the version's chat choices reference that `secrets` lacks, sorted; names only."""
    named = {name for step in version_choices(workflows) for choice in step.choices for name in choice.secrets}
    return sorted(name for name in named if not secrets.get(name))


def harness_secrets(workflows: Sequence[type[FactWorkflow]]) -> list[str]:
    """Return the secret names the version's declared harnesses reference, sorted (of a chat's choices, the default's)."""
    return sorted({n for cls in workflows for h in check.workflow_harnesses(cls) for n in h.secret_names()})


def lacking(names: Iterable[str], pool: str) -> list[str]:
    """Return which of the secret `names` this runner supplies to `pool`'s harnesses nowhere, read now; names only."""
    held = runner_secrets(pool)
    return [name for name in names if not held.get(name)]
