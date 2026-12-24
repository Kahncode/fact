"""
The questions of `fact runner join` and `configure` (`docs/spec/connecting-a-runner.md`, What `join` asks).

How this machine runs the pool, how many runs it takes at once, which harnesses it runs and the secrets they need. An
answer is asked only when it was not given as an option. The secrets go to the runner home as they are given, so one
quitting halfway keeps them; the pool itself is joined by the caller, from the `Answers`. Never prints a secret.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from fact.cli import harness_setup, machine_size, runner_docker
from fact.cli.codex_login import CodexSignIn
from fact.cli.harness_setup import CLAUDE, CLAUDE_TOKEN, CODEX, CODEX_KEY, HARNESSES, PI, PI_PROVIDERS, Harness
from fact.cli.prompts import Option, Prompts
from fact.cli.runner_home import Home, HomeError
from fact.core.factory_project import is_factory
from fact.core.machine_docker import MachineDocker
from fact.core.pools import pool_owner
from fact.core.runner_home import pool_env_file
from fact.core.runner_settings import RunType

RUN_TYPES: list[Option[RunType]] = [
    Option("docker", "In Docker", "each task in its own container"),
    Option("local", "Without a sandbox", "agents reach whatever this account can"),
]
AGAIN, LOCAL, ANYWAY = "again", "local", "anyway"


@dataclass(frozen=True)
class Answers:
    run_type: RunType
    slots: int | None  # None: the home's own stay


@dataclass(frozen=True)
class RunnerSetup:
    """Ask for one pool, `<project>/<pool>`, of the runner home."""

    home: Home
    pool: str
    prompts: Prompts

    @property
    def project(self) -> str:
        return pool_owner(self.pool)

    def ask(
        self,
        secrets: Sequence[str],
        *,
        run_type: RunType | None = None,
        slots: int | None = None,
        again: bool = False,
    ) -> Answers:
        """Ask what is not given; `secrets` are the names the project needs. `again`: a joined pool is configured."""
        run_type = self._run_type(run_type)
        if slots is None:
            slots = self._slots(run_type, again=again)
        picked = self._harnesses(secrets)
        needed = [*secrets, *self._own_secrets(picked, secrets)]
        for harness in harness_setup.to_install(picked, local=run_type == "local"):
            if harness is not CLAUDE or run_type == "local" or not self._held(CLAUDE_TOKEN):
                self._install(harness)
        for name in needed:
            if name == CODEX_KEY:
                self._codex(local=run_type == "local")
            else:
                self._secret(name)
        return Answers(run_type, slots)

    def _entry(self) -> dict[str, object]:
        entries = self.home.entries(self.home.read())
        return next((e for e in entries if e.get("pool") == self.pool), {})

    def _run_type(self, given: RunType | None) -> RunType:
        if given is None and is_factory(self.project):
            given = "docker"  # a factory pool never runs without a sandbox
        if given is None:
            current: RunType = "local" if self._entry().get("type") == "local" else "docker"
            given = self.prompts.select("How should this machine run tasks?", RUN_TYPES, current)
        return self._ready(given)

    def _ready(self, run_type: RunType) -> RunType:
        """
        Return `run_type` once the machine has what it needs, or the person goes on without it.

        `HomeError` when they stop at a Docker that is refused: its pool is not joined.
        """
        while True:
            refused = False
            if run_type == "docker":
                docker = machine_size.docker()
                refused = runner_docker.refused(docker)
                if docker is not None and not refused:
                    self._say_docker(docker)
                    return run_type
                problem = (
                    "Docker does not answer. Install it (https://docs.docker.com/get-started/get-docker/) or start it"
                )
                if refused:
                    self.prompts.say(runner_docker.rootless_steps())
                    problem = "Docker runs as a system daemon. Set rootless Docker up with the steps above"
            else:
                if machine_size.has_git_lfs():
                    return run_type
                problem = "git LFS is missing, which tasks without a sandbox need: https://git-lfs.com"
            hint = f"{self.pool} is not set up" if refused else "no task runs until it is there"
            options = [Option(AGAIN, "Check again"), Option(ANYWAY, "Finish anyway", hint)]
            if run_type == "docker" and not is_factory(self.project):
                options.insert(1, Option(LOCAL, "Run without a sandbox", RUN_TYPES[1].hint))
            answer = self.prompts.select(f"{problem}. Then:", options, AGAIN)
            if answer == ANYWAY and refused:
                msg = f"{self.pool} is not set up. Run the same command again once rootless Docker runs."
                raise HomeError(msg)
            if answer == ANYWAY:
                return run_type
            if answer == LOCAL:
                run_type = "local"

    def _say_docker(self, docker: MachineDocker) -> None:
        self.prompts.say(f"Docker is running: {runner_docker.described(docker)}.")
        if notice := runner_docker.limits_notice(docker):
            self.prompts.say(notice)

    def _slots(self, run_type: RunType, *, again: bool) -> int | None:
        data = self.home.read()
        held = (data.get("runner") or {}).get("slots")
        others = {str(e.get("pool")) for e in self.home.entries(data)} - {self.pool}
        if held is not None and not again:
            self.prompts.say(
                f"This machine takes {held} run(s) at once, shared fairly by every pool it serves"
                f"{f' ({len(others)} other)' if others else ''}. `fact runner configure --slots <n>` changes it."
            )
            return None
        size = (machine_size.docker_size() if run_type == "docker" else None) or machine_size.machine_size()
        self.prompts.say(
            f"This machine has {size.cpus} CPUs and {size.memory_gib} GB: one run per CPU or per "
            f"{machine_size.MEMORY_PER_SLOT_GIB} GB, whichever is fewer, is {size.suggested_slots}.\n"
            "Every pool it serves shares them. A project's own cap still applies: `max_concurrent_runs` in its "
            ".fact/project.yaml."
        )
        return self.prompts.number("How many runs at once on this machine?", held or size.suggested_slots)

    def _harnesses(self, secrets: Sequence[str]) -> list[Harness]:
        used = harness_setup.used_by(secrets)
        options = [Option(h, h.name, "used by this project" if h in used else "") for h in HARNESSES]
        held = [h for h, names in self._signs_in_with().items() if any(self._held(n) for n in names)]
        if CODEX not in held and self._codex_sign_in.held() is not None:
            held.append(CODEX)
        return self.prompts.pick("Which harnesses will it run?", options, held, used)

    @staticmethod
    def _signs_in_with() -> dict[Harness, Sequence[str]]:
        return {CLAUDE: [CLAUDE_TOKEN], CODEX: [CODEX_KEY], PI: list(PI_PROVIDERS)}

    def _own_secrets(self, picked: Sequence[Harness], secrets: Sequence[str]) -> list[str]:
        """Return the secrets of the harnesses picked beyond those the project references."""
        extra = []
        for harness, names in self._signs_in_with().items():
            if harness not in picked or any(n in secrets for n in names):
                continue
            held = [n for n in names if self._held(n)]
            if held or len(names) == 1:
                extra.append([*held, names[0]][0])
            else:
                providers = [Option(secret, name) for secret, name in PI_PROVIDERS.items()]
                extra.append(self.prompts.select("Pi's model provider?", providers, providers[0].value))
        return extra

    def _install(self, harness: Harness) -> None:
        if harness_setup.find(harness.command) is not None:
            return
        self.prompts.say(f"{harness.name} is not on this machine. Its official install:\n  {harness.install_line()}")
        if not self.prompts.confirm(f"Install {harness.name} now?"):
            return
        if harness_setup.install(harness):
            self.prompts.say(f"Installed {harness.name}.")
        else:
            self.prompts.say(f"{harness.name} did not install: run the line above, then `fact runner configure`.")

    @property
    def _codex_sign_in(self) -> CodexSignIn:
        return CodexSignIn(self.home.folder, self.pool, self.prompts)

    def _codex(self, *, local: bool) -> None:
        """Sign Codex in: with a ChatGPT plan, whose login Codex itself makes here, or with an API key."""
        sign_in = self._codex_sign_in
        if sign_in.way(key_held=bool(self._held(CODEX_KEY))) == "key":
            self._secret(CODEX_KEY)
            if self._held(CODEX_KEY):
                sign_in.drop_for_key()
        elif not sign_in.keep():
            if not local:  # a `local` pool's Codex was offered already
                self._install(CODEX)
            sign_in.sign_in()

    def _held(self, name: str) -> str:
        """Return where the runner finds the secret `name` for this pool, "" when it has none."""
        own = pool_env_file(self.home.folder, self.pool)
        files = (own, self.home.dotenv)
        return next((str(f) for f in files if self.home.env(f).get(name)), "")

    def _secret(self, name: str) -> None:
        if where := self._held(name):
            if self.prompts.confirm(f"{name} is already in {where}. Keep it?"):
                return
        elif name == CLAUDE_TOKEN:
            self.prompts.say("Claude Code signs in with a token: follow the steps, then paste the token it prints.")
        if name == CLAUDE_TOKEN and not harness_setup.make_claude_token():
            self.prompts.say("Make it with `claude setup-token`, here in another terminal or on any other machine.")
        value = self.prompts.secret(
            f"{name} (hidden; Enter alone to add it later):", harness_setup.secret_problem(name)
        )
        if not value:
            return
        shared = Option(value=True, name="Every project on this machine")
        only = Option(value=False, name=f"Only {self.project}")
        everyone = self.prompts.select(f"Use this {name} for:", [shared, only], default=True)
        target = self.home.dotenv if everyone else pool_env_file(self.home.folder, self.pool)
        self.home.set_env(name, value, target)
        if everyone and self._held(name) != str(target):  # the pool's own one would still win over it
            self.home.set_env(name, None, pool_env_file(self.home.folder, self.pool))
        self.prompts.say(f"Saved {name} in {target}.")
