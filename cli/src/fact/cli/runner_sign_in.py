"""
How a harness signs in on this machine, as `fact runner join` and `configure` ask it: a subscription or an API key.

`docs/spec/connecting-a-runner.md`, What `join` asks. A secret goes to the runner home as it is given: the shared
`.env`, or the pool's own file (`pools/<project>.<pool>.env`), whose keys win for that pool. The runner signs a harness
in with its subscription when it holds both (`fact.worker.secrets`), so an API key given in its place ends the
subscription's use where it is saved. Never prints a secret.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from fact.cli import harness_setup
from fact.cli.harness_setup import CLAUDE, CLAUDE_TOKEN, CODEX, PI_PROVIDERS, Harness
from fact.cli.prompts import Option, Prompts
from fact.cli.runner_home import Home
from fact.core.pools import pool_owner
from fact.core.runner_home import login_files, pool_env_file

Way = Literal["subscription", "api key"]
WAYS: list[Option[Way]] = [
    Option("subscription", "A subscription", "best on your own machine: a flat price, and fact leaves you a share"),
    Option("api key", "An API key", "best on a server or an unattended machine: billed per call, no usage windows"),
]


@dataclass(frozen=True)
class Held:
    """What a harness signs in with now: the way, the secret's name or the login file's, and the file holding it."""

    way: Way
    name: str
    file: Path


def offer_install(prompts: Prompts, harness: Harness) -> None:
    """Install a harness this machine lacks, by its official line, once the person agrees."""
    if harness_setup.find(harness.command) is not None:
        return
    prompts.say(f"{harness.name} is not on this machine. Its official install:\n  {harness.install_line()}")
    if not prompts.confirm(f"Install {harness.name} now?"):
        return
    if harness_setup.install(harness):
        prompts.say(f"Installed {harness.name}.")
    else:
        prompts.say(f"{harness.name} did not install: run the line above, then `fact runner configure`.")


@dataclass(frozen=True)
class SignInSetup:
    """Ask how each harness signs in for one pool, `<project>/<pool>`, of the runner home."""

    home: Home
    pool: str
    prompts: Prompts

    @property
    def _own(self) -> Path:
        return pool_env_file(self.home.folder, self.pool)

    def held(self, harness: Harness) -> Held | None:
        """Return what the runner signs `harness` in with for this pool, its subscription first; None: nothing."""
        if harness.subscription and (file := self._file_of(harness.subscription)):
            return Held("subscription", harness.subscription, file)
        found = ((key, self._file_of(key)) for key in harness.api_keys)
        return next((Held("api key", key, file) for key, file in found if file), None)

    def _file_of(self, name: str) -> Path | None:
        """Return the file of the runner home holding the secret or login file `name`, the pool's own first."""
        if name == CODEX.subscription:
            return next((path for path in login_files(name, self.pool) if path.is_file()), None)
        for file in (self._own, self.home.dotenv):
            values = self.home.env(file)
            if name in values:  # set empty in the pool's own file, the shared one is not used
                return file if values[name] else None
        return None

    def ask(self, harness: Harness, *, installed: bool) -> None:
        """Ask how `harness` signs in, unless the person keeps how it does. `installed`: its install was offered."""
        held = self.held(harness)
        if held is not None:
            how = "a subscription" if held.way == "subscription" else "an API key"
            if self.prompts.confirm(f"{harness.name} signs in with {how}, {held.name} in {held.file}. Keep it?"):
                return
        if self._way(harness, held) == "api key":
            self._api_key(harness)
        elif harness is CLAUDE:
            self._claude_token(installed=installed)
        else:
            self._codex_login()

    def _way(self, harness: Harness, held: Held | None) -> Way:
        if not harness.subscription:
            return "api key"
        return self.prompts.select(f"How does {harness.name} sign in?", WAYS, held.way if held else "subscription")

    def _claude_token(self, *, installed: bool) -> None:
        self.prompts.say("Claude Code signs in with a token: follow the steps, then paste the token it prints.")
        if not installed:  # a sandbox has its own: here it only makes the token
            offer_install(self.prompts, CLAUDE)
        if not harness_setup.make_claude_token():
            self.prompts.say("Make it with `claude setup-token`, here in another terminal or on any other machine.")
        self._secret(CLAUDE_TOKEN)

    def _codex_login(self) -> None:
        login = self.home.folder / CODEX.subscription
        self.prompts.say(
            "`fact runner` does not sign Codex in with a subscription yet. Until it does, run "
            f"`codex login --device-auth` with CODEX_HOME set to {login.parent}, which must exist: it writes "
            f"{login.name} there, for every pool of this machine."
        )

    def _api_key(self, harness: Harness) -> None:
        key = harness.api_keys[0]
        if len(harness.api_keys) > 1:
            providers = [Option(name, PI_PROVIDERS[name]) for name in harness.api_keys]
            key = self.prompts.select(f"{harness.name}'s model provider?", providers, key)
        saved = self._secret(key)
        if saved is None:
            return
        if harness is CLAUDE:
            self._end_token(saved)
        elif harness is CODEX and (login := self._file_of(CODEX.subscription)):
            self.prompts.say(
                f"Codex still signs in with its subscription while {login} exists: remove it to use the key."
            )

    def _end_token(self, saved: Path) -> None:
        """Stop using Claude Code's token where its API key was `saved`: it would win over the key."""
        held = self.held(CLAUDE)
        if held is None or held.way != "subscription":
            return
        if saved == self._own:  # empty here, it hides the shared one from this pool alone
            self.home.set_env(CLAUDE_TOKEN, "", self._own)
        else:
            self._forget_own(CLAUDE_TOKEN)
            self.home.set_env(CLAUDE_TOKEN, None)
        self.prompts.say(f"{CLAUDE_TOKEN} is no longer used: it would win over the API key.")

    def _secret(self, name: str) -> Path | None:
        """Ask for the secret `name` and save it; return the file it went to, None when it is left for later."""
        value = self.prompts.secret(
            f"{name} (hidden; Enter alone to add it later):", harness_setup.secret_problem(name)
        )
        if not value:
            return None
        shared = Option(value=True, name="Every project on this machine")
        only = Option(value=False, name=f"Only {pool_owner(self.pool)}")
        everyone = self.prompts.select(f"Use this {name} for:", [shared, only], default=True)
        target = self.home.dotenv if everyone else self._own
        self.home.set_env(name, value, target)
        if everyone:  # the pool's own one would still win over it
            self._forget_own(name)
        self.prompts.say(f"Saved {name} in {target}.")
        return target

    def _forget_own(self, name: str) -> None:
        if name in self.home.env(self._own):
            self.home.set_env(name, None, self._own)
