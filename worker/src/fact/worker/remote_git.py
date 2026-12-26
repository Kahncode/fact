"""
Run a git command that reaches GitHub for a project's home or base, falling back to the API's read token.

The first try is the caller's: a home's with the machine's own git login (`fact.worker.home_git`), a base's with no
credential (`fact.worker.bases`). Only when GitHub refuses it is the API asked for a token (`fact.worker.read_token`)
and the command run again with it. The token is in that command's environment alone (`git_token.push_config`), so git
writes it in no `.git/config`, and it is redacted from the output.
"""

from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path

from fact.core.refusals import RefusalClass
from fact.worker.git_token import GITHUB_URL, push_config, redactor
from fact.worker.host_git import run_git
from fact.worker.load_errors import WorkflowLoadError, git_error

NO_TOKEN = "it is private, or does not exist"  # noqa: S105 - why the API gave none, as far as the runner knows


async def remote_git(
    args: list[str],
    cwd: Path,
    *,
    env: Mapping[str, str] | None,
    token: Callable[[], Awaitable[str | None]],
    refused: Callable[[str], WorkflowLoadError],
) -> str:
    """
    Return the output of `git <args>`, run with `env` first, then with `token` when GitHub refuses access.

    `refused` makes the `access` error from why (no token, or git's output with one). Any other failure, with the
    token too, is `git_error`'s.
    """
    code, lines = await run_git(args, cwd, env)
    if code == 0:
        return "\n".join(lines)
    first = git_error(args, cwd, code, lines)
    if first.refusal_class != RefusalClass.ACCESS:
        raise first
    read = await token()
    if read is None:
        raise refused(NO_TOKEN) from first
    code, lines = await run_git(args, cwd, push_config(GITHUB_URL, read), redactor(read))
    if code == 0:
        return "\n".join(lines)
    again = git_error(args, cwd, code, lines)
    raise (refused(" ".join(lines)) if again.refusal_class == RefusalClass.ACCESS else again) from first
