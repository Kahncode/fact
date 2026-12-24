"""
Codex's login with a ChatGPT plan, as `fact runner join` and `configure` make it (`fact.cli.runner_sign_in` asks).

The login is a file Codex refreshes, so the runner home keeps one that every session shares: `codex/auth.json`, or
`pools/<project>.<pool>/codex/auth.json` for one pool alone (`fact.core.runner_home.login_files`). `codex login
--device-auth` makes it in a Codex home of its own in the runner home, removed afterwards, and only the login is kept: a
login that fails leaves the one before, and Codex never reads a configuration from the shared folder, which the pool's
containers can write.
"""

import tempfile
from dataclasses import dataclass
from pathlib import Path

from fact.cli import harness_setup
from fact.cli.harness_setup import CODEX
from fact.cli.prompts import Option, Prompts
from fact.core.harness_spec import HARNESS_LOGINS
from fact.core.pools import pool_owner, pool_slug
from fact.core.runner_home import POOLS_DIR

LOGIN = HARNESS_LOGINS[CODEX.id]
AUTH_FILE = Path(LOGIN).name
HOME_ENV = "CODEX_HOME"


def make_login(folder: Path, login: Path) -> bool:
    """Run `codex login --device-auth` in this terminal and keep its login as `login`; return whether it made one."""
    command = harness_setup.find(CODEX.command)
    if command is None:
        return False
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".codex-login-", dir=folder, ignore_cleanup_errors=True) as home:
        made = Path(home) / AUTH_FILE
        if harness_setup.RUN([command, "login", "--device-auth"], {HOME_ENV: home}) != 0 or not made.is_file():
            return False
        login.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        made.replace(login)  # in one step: a session reads the login before or this one
    return True


@dataclass(frozen=True)
class CodexSignIn:
    """Make or remove Codex's login for `pool` (`<project>/<pool>`) on the runner home `folder`."""

    folder: Path
    pool: str
    prompts: Prompts

    @property
    def shared(self) -> Path:
        return self.folder / LOGIN

    @property
    def own(self) -> Path:
        return self.folder / POOLS_DIR / pool_slug(self.pool) / LOGIN

    def drop_for_key(self) -> None:
        """Offer to remove the login, which would sign sessions in before the API key."""
        for login in (self.own, self.shared):
            if login.is_file() and self.prompts.confirm(
                f"The ChatGPT login {login} is used before an API key. Remove it?"
            ):
                login.unlink()

    def sign_in(self) -> None:
        """Make the login with `codex login --device-auth`, for the machine or the pool alone."""
        everyone = self.prompts.select(
            "Use this Codex login for:",
            [
                Option(value=True, name="Every project on this machine"),
                Option(value=False, name=f"Only {pool_owner(self.pool)}"),
            ],
            default=True,
        )
        login = self.shared if everyone else self.own
        self.prompts.say(
            "Codex signs in with a code you enter in your browser. The ChatGPT account must allow it first: turn on"
            " device code login in ChatGPT's Settings, Security."
        )
        if not make_login(self.folder, login):
            self.prompts.say("Codex did not sign in, so nothing changed. `fact runner configure` tries again.")
            return
        if everyone:  # the pool's own one would still win over it
            self.own.unlink(missing_ok=True)
        self.prompts.say(f"Saved Codex's login in {login}.")
