"""
How a harness signs in on this machine, as `fact runner join` and `configure` ask it: a subscription or an API key.

`docs/spec/connecting-a-runner.md`, What `join` asks and What `configure` asks. `join` asks whether a sign-in is for
every pool or its own alone; `configure` knows: every pool under All pools, else the pool's own (`ask_own`). A secret goes to the runner home as it is given: the shared
`.env`, or the pool's own file (`pools/<project>.<pool>.env`), whose keys win for that pool. The runner signs a harness
in with its subscription when it holds both (`fact.worker.secrets`), so an API key given in its place ends the use of
Claude Code's token where it is saved, and of Codex's login (`fact.cli.codex_login`). Never prints a secret.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from fact.cli import harness_setup
from fact.cli.codex_login import CodexSignIn
from fact.cli.harness_setup import CLAUDE, CLAUDE_KEY, CLAUDE_TOKEN, CODEX, PI_PROVIDERS, Harness
from fact.cli.prompts import Option, Prompts
from fact.core.pools import pool_owner
from fact.core.runner_home import held_login, pool_env_file
from fact.core.runner_home_files import Home

Way = Literal["subscription", "api key"]
WAYS: list[Option[Way]] = [
    Option("subscription", "A subscription", "best on your own machine: a flat price, and fact leaves you a share"),
    Option("api key", "An API key", "best on a server or an unattended machine: billed per call, no usage windows"),
]
KEEP, GIVE, REMOVE = "keep", "give", "remove"


@dataclass(frozen=True)
class Held:
    """What a harness signs in with now: the way, the secret's name or the login file's, and the file holding it."""

    way: Way
    name: str
    file: Path

    @property
    def how(self) -> str:
        return "a subscription" if self.way == "subscription" else "an API key"


def offer_install(prompts: Prompts, harness: Harness, configure: str = Home.configure) -> None:
    """Install a harness this machine lacks, by its official line, once the person agrees."""
    if harness_setup.find(harness.command) is not None:
        return
    prompts.say(f"{harness.name} is not on this machine. Its official install:\n  {harness.install_line()}")
    if not prompts.confirm(f"Install {harness.name} now?"):
        return
    if harness_setup.install(harness):
        prompts.say(f"Installed {harness.name}.")
    else:
        prompts.say(f"{harness.name} did not install: run the line above, then `{configure}`.")


def held_sign_in(home: Home, pool: str | None, harness: Harness) -> Held | None:
    """Return what the runner signs `harness` in with for `pool` (None: every pool), its subscription first."""
    if harness.subscription and (file := _file_of(home, pool, harness.subscription)):
        return Held("subscription", harness.subscription, file)
    own = _own_file(home, pool)
    found = [Held("api key", key, file) for key in harness.api_keys if (file := _file_of(home, pool, key))]
    return next((h for h in found if h.file == own), found[0] if found else None)


def _own_file(home: Home, pool: str | None) -> Path | None:
    return pool_env_file(home.folder, pool) if pool else None


def _file_of(home: Home, pool: str | None, name: str) -> Path | None:
    """Return the file of the runner home holding the secret or login file `name`, the pool's own first."""
    if name == CODEX.subscription:
        return held_login(pool, name)
    for file in filter(None, (_own_file(home, pool), home.dotenv)):
        values = home.env(file)
        if name in values:  # set empty in the pool's own file, the shared one is not used
            return file if values[name] else None
    return None


@dataclass(frozen=True)
class SignInSetup:
    """
    Ask how each harness signs in on the runner home, for `pool` (`<project>/<pool>`), or for every pool (None).

    `alone`: what is given is for `pool` alone; else, with a pool, the person is asked.
    """

    home: Home
    pool: str | None
    prompts: Prompts
    alone: bool = False

    @property
    def _own(self) -> Path | None:
        return _own_file(self.home, self.pool)

    @property
    def _codex(self) -> CodexSignIn:
        return CodexSignIn(self.home.logins, self.pool, self.prompts, self.home.configure)

    def ask(self, harness: Harness, *, installed: bool) -> None:
        """Ask how `harness` signs in, unless the person keeps how it does. `installed`: its install was offered."""
        held = held_sign_in(self.home, self.pool, harness)
        if held is not None:
            now = f"{harness.name} signs in with {held.how}, {held.name} in {held.file}."
            if self.prompts.confirm(f"{now} Keep it?"):
                return
        self._give(harness, held, installed=installed)

    def ask_own(self, harness: Harness, *, installed: bool) -> None:
        """Say where the pool gets `harness`'s sign-in now, then keep it, give its own or go back to the shared one."""
        held, own = held_sign_in(self.home, self.pool, harness), self._own_names(harness)
        if held is None:
            now = f"{harness.name} has no sign-in for {self.pool}."
        else:
            whose = "its own" if held.name in own else "the shared one"
            now = f"{harness.name} signs in for {self.pool} with {held.how}, {whose}: {held.name} in {held.file}."
        options = [Option(KEEP, "Keep it so"), Option(GIVE, f"Give one for {self.pool} alone")]
        if own:
            options.append(Option(REMOVE, "Remove its own, to use the shared one", f"removes {', '.join(own)}"))
        answer = self.prompts.select(f"{now} Then:", options, KEEP)
        if answer == GIVE:
            self._give(harness, held, installed=installed)
        elif answer == REMOVE:
            self._remove_own(harness, own)

    def _own_names(self, harness: Harness) -> list[str]:
        """Return what the pool alone sets of `harness`'s sign-ins, by name: its secrets, and its login file."""
        values = self.home.env(self._own) if self._own else {}
        names = [name for name in (harness.subscription, *harness.api_keys) if name in values]
        return [CODEX.subscription, *names] if harness is CODEX and self._codex.sets_own() else names

    def _remove_own(self, harness: Harness, names: list[str]) -> None:
        for name in names:
            self._forget_own(name)
        if harness is CODEX:
            self._codex.forget_own()
        if CLAUDE_KEY in names and not self.home.env(self._own).get(CLAUDE_TOKEN):  # set empty for that key, Pi's too
            self._forget_own(CLAUDE_TOKEN)
        self.prompts.say(f"Removed {', '.join(names)} of {self.pool} alone.")
        if held_sign_in(self.home, self.pool, harness) is None:
            self.prompts.say(f"No shared sign-in for {harness.name}: `fact runner configure`, All pools, gives one.")

    def _give(self, harness: Harness, held: Held | None, *, installed: bool) -> None:
        if self._way(harness, held) == "api key":
            self._api_key(harness)
        elif harness is CLAUDE:
            self._claude_token(installed=installed)
        else:
            self._codex_login(installed=installed)

    def _way(self, harness: Harness, held: Held | None) -> Way:
        if not harness.subscription:
            return "api key"
        return self.prompts.select(f"How does {harness.name} sign in?", WAYS, held.way if held else "subscription")

    def _claude_token(self, *, installed: bool) -> None:
        self.prompts.say("Claude Code signs in with a token: follow the steps, then paste the token it prints.")
        if not installed:  # a sandbox has its own: here it only makes the token
            offer_install(self.prompts, CLAUDE, self.home.configure)
        if not harness_setup.make_claude_token():
            self.prompts.say("Make it with `claude setup-token`, here in another terminal or on any other machine.")
        self._secret(CLAUDE_TOKEN)

    def _codex_login(self, *, installed: bool) -> None:
        if not installed:  # a sandbox has its own: here it only makes the login
            offer_install(self.prompts, CODEX, self.home.configure)
        self._codex.sign_in(everyone=self._everyone("Codex login"))

    def _everyone(self, what: str) -> bool:
        """Whether `what` is for every pool, asked only when it may be for the pool alone too (`join`)."""
        if self.pool is None or self.alone:
            return not self.alone
        shared = Option(value=True, name="Every project on this machine")
        only = Option(value=False, name=f"Only {pool_owner(self.pool)}")
        return self.prompts.select(f"Use this {what} for:", [shared, only], default=True)

    def _api_key(self, harness: Harness) -> None:
        key = harness.api_keys[0]
        if len(harness.api_keys) > 1:
            providers = [Option(name, PI_PROVIDERS[name]) for name in harness.api_keys]
            key = self.prompts.select(f"{harness.name}'s model provider?", providers, key)
        saved = self._secret(key)
        if harness is CLAUDE and saved is not None:
            self._end_token(saved)
        elif (
            harness is CODEX
            and (file := _file_of(self.home, self.pool, key))
            and (saved or not self.alone or file == self._own)
        ):
            self._codex.drop_for_key(everyone=file != self._own)  # the key given now or before

    def _end_token(self, saved: Path) -> None:
        """Stop using Claude Code's token where its API key was `saved`: it would win over the key."""
        held = held_sign_in(self.home, self.pool, CLAUDE)
        if saved == self._own:  # empty here, it hides the shared one, also one given later, from this pool alone
            self.home.set_env(CLAUDE_TOKEN, "", self._own)
        else:
            self._forget_own(CLAUDE_TOKEN)
            self.home.set_env(CLAUDE_TOKEN, None)
        if held is not None and held.way == "subscription":
            self.prompts.say(f"{CLAUDE_TOKEN} is no longer used: it would win over the API key.")

    def _secret(self, name: str) -> Path | None:
        """Ask for the secret `name` and save it; return the file it went to, None when it is left for later."""
        value = self.prompts.secret(
            f"{name} (hidden; Enter alone to add it later):", harness_setup.secret_problem(name)
        )
        if not value:
            return None
        everyone = self._everyone(name)
        target = self.home.dotenv if everyone or self._own is None else self._own
        self.home.set_env(name, value, target)
        if everyone:  # the pool's own one would still win over it
            self._forget_own(name)
        self.prompts.say(f"Saved {name} in {target}.")
        return target

    def _forget_own(self, name: str) -> None:
        if self._own is not None and name in self.home.env(self._own):
            self.home.set_env(name, None, self._own)
