"""
How a push's write token reaches git (`fact.worker.git_push`, `fact.worker.plan_land`): only through the environment.

As `GITHUB_TOKEN` (`TOKEN_ENV`, which the credential helper fact passes on the `docker` pool reads, and which keeps the
runner from adding its read token) and as an `http.<url>.extraHeader` for `https://github.com/` in
`GIT_CONFIG_COUNT`/`GIT_CONFIG_KEY_n`/`GIT_CONFIG_VALUE_n`, with no credential helper or prompt; `redactor` hides it,
raw or inside its header, from every output line handed to the caller.
"""

import base64
from collections.abc import Callable

from fact.worker.runners.sandbox_git import TOKEN_ENV

REDACTED = "***"
GITHUB_URL = "https://github.com/"  # the write token's header goes to GitHub only


def auth_header(token: str) -> str:
    """Build the header GitHub accepts for an installation token over HTTPS."""
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode("ascii")
    return f"Authorization: Basic {basic}"


def redactor(token: str | None) -> Callable[[str], str]:
    """Hide the token, raw or inside its Basic header, from a line of output."""
    secrets = [] if not token else [token, auth_header(token).rpartition(" ")[2]]

    def redact(text: str) -> str:
        for secret in secrets:
            text = text.replace(secret, REDACTED)
        return text

    return redact


def push_config(url: str, token: str | None) -> dict[str, str]:
    """
    Environment for `git push`: the token as an `http.<url>.extraHeader`, and no credential helper or prompt.

    The token normally authenticates on its own. If GitHub rejects it, clearing the helpers and askpass (including
    the `GIT_ASKPASS` that VS Code's terminal sets) makes the push fail, instead of prompting or pushing as the user.
    """
    entries = [("core.askPass", ""), ("credential.helper", "")]  # an empty value resets the helper list
    if token:
        entries.append((f"http.{url}.extraHeader", auth_header(token)))
    env = {"GIT_CONFIG_COUNT": str(len(entries)), "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": ""}
    for i, (key, value) in enumerate(entries):
        env[f"GIT_CONFIG_KEY_{i}"] = key
        env[f"GIT_CONFIG_VALUE_{i}"] = value
    return env


def push_env(token: str | None) -> dict[str, str]:
    """Environment of the push commands: the write token, and no credential prompt."""
    env = push_config(GITHUB_URL, token)
    if token:
        env[TOKEN_ENV] = token
    return env
