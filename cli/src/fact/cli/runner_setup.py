"""
The questions of `fact runner join` and `configure` (`docs/spec/connecting-a-runner.md`, What `join` asks).

The machine's (`MachineSetup`): how many runs it takes at once, which harnesses it runs, how each signs in for every
pool, and, for `configure` alone, how much of each subscription is left to the person (`fact.cli.runner_reserves`). A pool's (`PoolSetup`): how this machine runs it, and its own sign-ins. `join` asks both in one flow, `configure`
one or the other. An answer is asked only when it was not given as an option. The secrets go to the runner home as they
are given (`fact.cli.runner_sign_in`), so one quitting halfway keeps them; the rest is saved by the caller.
"""

from dataclasses import dataclass

from fact.cli import machine_size, runner_docker
from fact.cli.harness_setup import HARNESSES, Harness
from fact.cli.prompts import Option, Prompts
from fact.cli.runner_home_pools import Machine
from fact.cli.runner_reserves import ask_reserves, subscribed
from fact.cli.runner_sign_in import SignInSetup, held_sign_in, offer_install
from fact.core.machine_docker import MachineDocker
from fact.core.runner_home_files import Home, HomeError
from fact.core.runner_settings import RunType

RUN_TYPES: list[Option[RunType]] = [
    Option("docker", "In Docker", "each task in its own container"),
    Option("local", "Without a sandbox", "agents reach whatever this account can"),
]
AGAIN, LOCAL, ANYWAY = "again", "local", "anyway"


@dataclass(frozen=True)
class MachineSetup:
    """Ask what the machine sets for every pool of the runner home."""

    home: Home
    prompts: Prompts

    def ask(self) -> Machine:
        """Ask the slots, the harnesses, their shared sign-ins and usage reserves, what is set as the defaults."""
        run_types = {e.get("type", "docker") for e in self.home.entries(self.home.read())}
        slots = self.ask_slots(in_docker="docker" in run_types)
        picked = self.pick_harnesses([h for h in HARNESSES if self._runs(h)])
        self.sign_in(picked, SignInSetup(self.home, None, self.prompts), local="local" in run_types)
        reserves = {} if self.home.dev else ask_reserves(self.home, self.prompts, picked)  # there the settings files'
        return Machine(slots, [h.id for h in picked], reserves)

    def recorded(self) -> list[Harness] | None:
        """Return the harnesses the machine runs; None: it was never asked."""
        ids = (self.home.read().get("runner") or {}).get("harnesses")
        return None if ids is None else [h for h in HARNESSES if h.id in ids]

    def _runs(self, harness: Harness) -> bool:
        """Whether the machine runs `harness`; one never asked runs those that sign in, for one pool alone too."""
        if (recorded := self.recorded()) is not None:
            return harness in recorded
        pools = [str(e.get("pool")) for e in self.home.entries(self.home.read())]
        return any(held_sign_in(self.home, pool, harness) for pool in (None, *pools))

    def sign_in(self, harnesses: list[Harness], sign_ins: SignInSetup, *, local: bool) -> None:
        """Ask how each harness signs in, after its install where a `local` pool runs it: a sandbox image has them all."""
        for harness in harnesses if local else []:
            offer_install(self.prompts, harness, self.home.configure)
        for harness in harnesses:
            sign_ins.ask(harness, installed=local)

    def say_slots(self, held: int, pool: str) -> None:
        """Say how many runs the machine takes already, shared with `pool`, which joins."""
        others = {str(e.get("pool")) for e in self.home.entries(self.home.read())} - {pool}
        self.prompts.say(
            f"This machine takes {held} run(s) at once, shared fairly by every pool it serves"
            f"{f' ({len(others)} other)' if others else ''}. `{self.home.configure} --slots <n>` changes it."
        )

    def held_slots(self) -> int | None:
        return (self.home.read().get("runner") or {}).get("slots")

    def ask_slots(self, *, in_docker: bool) -> int:
        size = (machine_size.docker_size() if in_docker else None) or machine_size.machine_size()
        self.prompts.say(
            f"This machine has {size.cpus} CPUs and {size.memory_gib} GB: one run per CPU or per "
            f"{machine_size.MEMORY_PER_SLOT_GIB} GB, whichever is fewer, is {size.suggested_slots}.\n"
            "Every pool it serves shares them. A pool has no other limit, unless its project caps it with "
            "`max_concurrent_runs` in its .fact/project.yaml."
        )
        return self.prompts.number("How many runs at once on this machine?", self.held_slots() or size.suggested_slots)

    def pick_harnesses(self, ticked: list[Harness]) -> list[Harness]:
        picked = self.prompts.pick("Which harnesses will it run?", [Option(h, h.name) for h in HARNESSES], ticked)
        if not picked:
            self.prompts.say(f"No harness ticked: no agent can run here until `{self.home.configure}` adds one.")
        return picked


@dataclass(frozen=True)
class PoolSetup:
    """Ask for one pool, `<project>/<pool>`, of the runner home."""

    home: Home
    pool: str
    prompts: Prompts

    @property
    def _machine(self) -> MachineSetup:
        return MachineSetup(self.home, self.prompts)

    def join(self, *, run_type: RunType | None = None, slots: int | None = None) -> tuple[RunType, Machine]:
        """Ask what is not given to join the pool: how it runs, and the machine's own settings."""
        run_type = self._run_type(run_type)
        if slots is None and (held := self._machine.held_slots()) is not None:
            self._machine.say_slots(held, self.pool)
        elif slots is None:
            slots = self._machine.ask_slots(in_docker=run_type == "docker")
        picked = self._machine.pick_harnesses(self._machine.recorded() or [])
        sign_ins = SignInSetup(self.home, None if self.home.dev else self.pool, self.prompts)
        self._machine.sign_in(picked, sign_ins, local=run_type == "local")
        if not self.home.dev and any(subscribed(self.home, h, self.pool) for h in picked):
            self.prompts.say(
                "fact pauses before it uses up a subscription, to leave you a share: "
                f"`{self.home.configure}`, All pools, changes how much."
            )
        return run_type, Machine(slots, [h.id for h in picked])

    def ask(self) -> RunType:
        """Ask how a joined pool runs, and its own sign-ins (`fact dev`'s has none); what is the machine's stays."""
        run_type = self._run_type(None)
        local = run_type == "local"
        sign_ins = SignInSetup(self.home, self.pool, self.prompts, alone=True)
        harnesses = self._machine.recorded()
        if harnesses is None:  # never asked: it runs those that sign in
            harnesses = [h for h in HARNESSES if held_sign_in(self.home, self.pool, h)]
        if not harnesses:
            self.prompts.say(f"This machine runs no harness yet: `{self.home.configure}`, All pools, adds one.")
        for harness in harnesses if local else []:
            offer_install(self.prompts, harness, self.home.configure)
        for harness in harnesses if not self.home.dev else []:  # there each is every project's
            sign_ins.ask_own(harness, installed=local)
        return run_type

    def _entry(self) -> dict[str, object]:
        entries = self.home.entries(self.home.read())
        return next((e for e in entries if e.get("pool") == self.pool), {})

    def _run_type(self, given: RunType | None) -> RunType:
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
                refused = not self.home.dev and runner_docker.refused(docker)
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
            if run_type == "docker":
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
