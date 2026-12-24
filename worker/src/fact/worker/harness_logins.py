"""
What a harness command signs in with, as its session starts: its secrets filled in, or the login file it is told of.

A login file (`fact.core.harness_spec.LoginFile`) is the machine's one copy, which the agent's CLI refreshes in place:
the command gets its path where it runs (`Runner.login_file`) in `FACT_HARNESS_LOGIN`, and the harness links to it. The
tokens it holds as the session starts are scrubbed from what the step stores, as a secret's value is.
"""

import json
from collections.abc import Iterator, Mapping

from fact.core.harness_spec import LOGIN_ENV, Harness
from fact.core.types import WorkspaceHandle
from fact.worker import harness_files
from fact.worker.runners import Runner, RunnerError
from fact.worker.secrets import Logins, fill, login_used
from temporalio.exceptions import ApplicationError


async def signed_in(
    runner: Runner, handle: WorkspaceHandle, harness: Harness, secrets: Mapping[str, str], logins: Logins
) -> tuple[dict[str, str], dict[str, str]]:
    """
    Return the harness's environment, its sign-in included, and the secret values it holds by name (to scrub).

    `MissingSecretError` when the machine lacks one; an `ApplicationError`, retried, for the runner's own trouble.
    """
    env, held = fill(harness, secrets, logins)
    login = login_used(harness, secrets, logins)
    if login is None:
        return env, held
    try:
        path = await runner.login_file(handle, login)
        content = await _content(runner, handle, path)
    except RunnerError as exc:
        raise ApplicationError(str(exc)) from exc
    return env | {LOGIN_ENV: path}, held | {f"{login.parent.name} login {k}": v for k, v in _tokens(content)}


async def _content(runner: Runner, handle: WorkspaceHandle, path: str) -> object:
    """Return the login's JSON; None when it cannot be read there, which the harness reports."""
    try:
        return json.loads(await harness_files.read_bytes(runner, handle, path) or b"null")
    except RunnerError, ValueError:
        return None


def _tokens(content: object) -> Iterator[tuple[str, str]]:
    """Yield each token or key in the login's JSON, by its name there."""
    if not isinstance(content, dict):
        return
    for name, value in content.items():
        if isinstance(value, dict):
            yield from _tokens(value)
        elif isinstance(value, str) and value and ("token" in name.lower() or "key" in name.lower()):
            yield name, value
