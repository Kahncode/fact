"""
The secrets a runner's pool supplies to harness commands (`docs/spec/harnesses.md`, Harnesses: Secrets).

A harness value references each secret by name (`fact.sdk.secret`); the runner fills it when it starts that command,
from the environment its pool supplies: on your own machine (`local`, `docker`) the pool's env file
(`pools/<project>.<pool>.env` beside `fact.yaml`) over the runner's shared `.env` over its process environment, read
again at each use (`fact.core.runner_home`), the project's Actions secrets on GitHub runners (the runner workflow passes them as JSON in `FACT_SECRETS`,
`${{ toJSON(secrets) }}`, which the job reads once and removes from its environment so no subprocess inherits it).
fact stores none. A value goes to the command whose step references it and nowhere else: never into a Temporal payload,
and the step's log and transcripts are scrubbed of it (`fact.core.secrets.scrub_held`). A name the runner cannot supply refuses the
project version on that runner, a `machine` refusal (`missing_problem`).
"""

import json
import os
from collections.abc import Iterable, Mapping, MutableMapping, Sequence

from fact.core.harness_spec import Harness, Secret
from fact.core.settings import dotenv_values_here, pool_dotenv_values
from fact.sdk import check
from fact.sdk.base import FactWorkflow
from fact.worker.load_errors import SECRET, WorkflowLoadError
from fact.worker.version_choices import version_choices

CLAUDE_CODE_TOKEN = "CLAUDE_CODE_OAUTH_TOKEN"  # noqa: S105 - the name `claude_code()` references
CODEX_KEY = "CODEX_API_KEY"  # the name `codex()` references
JOB_SECRETS_VAR = "FACT_SECRETS"  # pragma: allowlist secret


class MissingSecretError(LookupError):
    """A harness references secrets the runner's environment does not set; names them, never a value."""

    def __init__(self, names: Iterable[str]) -> None:
        self.names = sorted(names)
        super().__init__(f"missing secret(s) {', '.join(self.names)}")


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


def missing(harnesses: Iterable[Harness], secrets: Mapping[str, str]) -> list[str]:
    """Return the secret names the harnesses reference that `secrets` does not set (or sets empty), sorted."""
    return sorted({n for h in harnesses for n in h.secret_names() if not secrets.get(n)})


def fill(harness: Harness, secrets: Mapping[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    """Return the harness's environment with each secret filled in, and the secrets it holds by name (to scrub)."""
    if lacking := missing([harness], secrets):
        raise MissingSecretError(lacking)
    env: dict[str, str] = {}
    held: dict[str, str] = {}
    for name, value in harness.environment.items():
        if isinstance(value, Secret):
            env[name] = secrets[value.secret]
            held[value.secret] = env[name]
        else:
            env[name] = value
    return env, held


def missing_problem(who: str, lacking: Iterable[str]) -> str:
    """Say which secrets `who` (a project's harnesses, a step's) references that the runner lacks, and where to add them."""
    lacking = list(lacking)
    hints = {CLAUDE_CODE_TOKEN: "Claude Code's: `claude setup-token`", CODEX_KEY: "Codex's: an OpenAI API key"}
    hint = "".join(f" ({hints[n]})" for n in lacking if n in hints)
    return (
        f"{who} reference secret(s) {', '.join(lacking)}, which this runner's environment does not set: add each to "
        f"the runner's .env (or the pool's pools/<project>.<pool>.env){hint}, or, on GitHub runners, to the "
        "repository's Actions secrets"
    )


def missing_choice_secrets(workflows: Sequence[type[FactWorkflow]], secrets: Mapping[str, str]) -> list[str]:
    """Return the secret names the version's chat choices reference that `secrets` lacks, sorted; names only."""
    named = {name for step in version_choices(workflows) for choice in step.choices for name in choice.secrets}
    return sorted(name for name in named if not secrets.get(name))


def check_secrets(project: str, workflows: Sequence[type[FactWorkflow]], secrets: Mapping[str, str]) -> None:
    """
    Refuse the version (`machine`) when its harnesses reference a secret `secrets` lacks; never names a value.

    Of an interactive step with choices only the default is required (`check.workflow_harnesses` gives it as the step's
    harness): another choice missing its secret is shown off in the picker (`missing_choice_secrets`).
    """
    harnesses = [h for cls in workflows for h in check.workflow_harnesses(cls)]
    if lacking := missing(harnesses, secrets):
        message = missing_problem(f"project {project}: its harnesses", lacking)
        raise WorkflowLoadError(message, cause=SECRET, subject=",".join(lacking))
