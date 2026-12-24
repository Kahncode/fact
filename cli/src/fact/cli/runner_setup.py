"""
The questions of `fact runner join` and `configure` (`docs/spec/connecting-a-runner.md`, What `join` asks).

How this machine runs the pool, how many runs it takes at once, which harnesses it runs and how each signs in
(`fact.cli.runner_sign_in`). An answer is asked only when it was not given as an option. The secrets go to the runner
home as they are given, so one quitting halfway keeps them; the pool itself is joined by the caller, from the `Answers`.
"""

from dataclasses import dataclass

from fact.cli import machine_size, runner_docker
from fact.cli.harness_setup import HARNESSES, Harness
from fact.cli.prompts import Option, Prompts
from fact.cli.runner_home import Home, HomeError
from fact.cli.runner_sign_in import SignInSetup, offer_install
from fact.core.factory_project import is_factory
from fact.core.machine_docker import MachineDocker
from fact.core.pools import pool_owner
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
    harnesses: list[str]  # the machine's, by name (`RunnerSettings.harnesses`)


@dataclass(frozen=True)
class RunnerSetup:
    """Ask for one pool, `<project>/<pool>`, of the runner home."""

    home: Home
    pool: str
    prompts: Prompts

    @property
    def project(self) -> str:
        return pool_owner(self.pool)

    @property
    def _sign_ins(self) -> SignInSetup:
        return SignInSetup(self.home, self.pool, self.prompts)

    def ask(self, *, run_type: RunType | None = None, slots: int | None = None, again: bool = False) -> Answers:
        """Ask what is not given. `again`: a joined pool is configured."""
        run_type = self._run_type(run_type)
        if slots is None:
            slots = self._slots(run_type, again=again)
        picked = self._harnesses(again=again)
        local = run_type == "local"  # a sandbox image has them all
        for harness in picked if local else []:
            offer_install(self.prompts, harness)
        for harness in picked:
            self._sign_ins.ask(harness, installed=local)
        return Answers(run_type, slots, [h.id for h in picked])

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

    def _harnesses(self, *, again: bool) -> list[Harness]:
        """Ask which harnesses the machine runs: those it runs already ticked, none on a first `join`."""
        recorded = (self.home.read().get("runner") or {}).get("harnesses")
        if recorded is not None:
            ticked = [h for h in HARNESSES if h.id in recorded]
        else:
            ticked = [h for h in HARNESSES if again and self._sign_ins.held(h)]
        picked = self.prompts.pick("Which harnesses will it run?", [Option(h, h.name) for h in HARNESSES], ticked)
        if not picked:
            self.prompts.say("No harness ticked: no agent can run here until `fact runner configure` adds one.")
        return picked
