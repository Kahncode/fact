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
from fact.cli.prompts import Prompts
from fact.core.harness_spec import HARNESS_LOGINS
from fact.core.pools import pool_slug
from fact.core.runner_home import POOLS_DIR, shared_login_unused
from fact.core.runner_home_files import Home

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


def use_shared(pool: str) -> None:
    """Let `pool` sign in with the shared login again: it no longer has the API key that kept it from it."""
    shared_login_unused(LOGIN, pool).unlink(missing_ok=True)


@dataclass(frozen=True)
class CodexSignIn:
    """Make or remove Codex's login on the runner home `folder`: the shared one, or `pool`'s own (None: no pool)."""

    folder: Path
    pool: str | None
    prompts: Prompts
    configure: str = Home.configure

    @property
    def shared(self) -> Path:
        return self.folder / LOGIN

    @property
    def own(self) -> Path | None:
        return self.folder / POOLS_DIR / pool_slug(self.pool) / LOGIN if self.pool else None

    def drop_for_key(self, *, everyone: bool) -> None:
        """Stop using the login, which would sign sessions in before the API key given for every pool, or this one."""
        for login in (self.own, self.shared if everyone else None):
            if (
                login is not None
                and login.is_file()
                and self.prompts.confirm(f"The ChatGPT login {login} is used before an API key. Remove it?")
            ):
                login.unlink()
        if self.pool is None:
            return
        if everyone:  # the pool has no key of its own: a shared login made later is for it too
            use_shared(self.pool)
            return
        unused = shared_login_unused(LOGIN, self.pool)  # the other pools keep the shared login
        unused.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        unused.touch()
        if self.shared.is_file():
            self.prompts.say(f"{self.pool} no longer uses the shared ChatGPT login: it would win over the API key.")

    def sets_own(self) -> bool:
        """Whether the pool has a login of its own, or is kept from the shared one."""
        if self.pool is None or self.own is None:
            return False
        return self.own.is_file() or shared_login_unused(LOGIN, self.pool).is_file()

    def forget_own(self) -> None:
        """Remove the pool's own login, and what keeps it from the shared one."""
        if self.pool is not None and self.own is not None:
            self.own.unlink(missing_ok=True)
            use_shared(self.pool)

    def sign_in(self, *, everyone: bool) -> None:
        """Make the login with `codex login --device-auth`, for the machine or the pool alone."""
        login = self.shared if everyone or self.own is None else self.own
        self.prompts.say(
            "Codex signs in with a code you enter in your browser. The ChatGPT account must allow it first: turn on"
            " device code login in ChatGPT's Settings, Security."
        )
        if not make_login(self.folder, login):
            self.prompts.say(f"Codex did not sign in, so nothing changed. `{self.configure}` tries again.")
            return
        if everyone:  # the pool's own one would still win over it
            self.forget_own()
        self.prompts.say(f"Saved Codex's login in {login}.")
