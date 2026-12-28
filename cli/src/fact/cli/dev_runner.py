"""
`fact dev`'s runner: it serves the pools joined with `fact runner join --dev`, each with its pool token, like any other.

A pool is a project's, and its token is made in the project's Settings, Runners: the factory's own credential is never
a runner credential (`docs/spec/runner-pools.md`, A runner decides how it runs a pool). `fact dev` reads the settings
again each time its supervisor asks (`fact.cli.processes.ChildSpec.prepare`), so its runner starts by itself once a
pool and its token are there; until then it says once what is missing, and a generation with no runner to wait for
counts as started: it holds up no upgrade.

The runner reads its pools itself, from the `fact.local.yaml` and `.env` of the checkout it runs from (its pin's copies,
`fact.core.dev_home_files.copy_to_pins`), and again as soon as one changes (`fact.worker.runner_config`). None is given in its
environment, which would win over those files at each later read: a pool joined later would need a restart. It is told
the checkout `fact dev` was started in, where it removes a pool whose token is revoked.
"""

from collections.abc import Callable
from pathlib import Path

import yaml
from fact.core import generations
from fact.core.dev_home_files import DEV_CHECKOUT_VAR
from fact.core.generations import Generation
from fact.core.runner_auth import API_URL_VAR, token_problem
from fact.core.settings import REPO_ROOT, Settings

NO_POOLS = (
    "no runner: no pool is joined. In a project's Settings, Runners, press Connect a runner and run the command it "
    "gives in this checkout: the runner then starts by itself"
)


class DevRunner:
    """What `fact dev`'s runner starts with, asked before each start; None until it has a pool to serve."""

    def __init__(self, settings: Settings, log: Callable[[str], None], checkout: Path = REPO_ROOT) -> None:
        self._settings, self._log = settings, log
        self._checkout = checkout  # the one `fact dev` was started in, whose files its runner's pools are in
        self._said = ""  # the last problem logged, so a wait is said once

    def prepare(self, generation: Generation | None) -> Callable[[], dict[str, str] | None]:
        """Return what `ChildSpec.prepare` calls for the runner of `generation` (None: the source tree's)."""

        def ready() -> dict[str, str] | None:
            problem, env = self._read()
            if problem and problem != self._said:
                self._log(problem)
            self._said = problem
            if env is None and generation is not None:
                generations.mark_started(generations.generations_dir(self._settings.data_dir), generation.id)
            return env

        return ready

    def _read(self) -> tuple[str, dict[str, str] | None]:
        """Return why the runner cannot start ("" when it can) and its variables."""
        try:
            fresh = type(self._settings)()
        except (ValueError, yaml.YAMLError) as exc:  # a hand edit half done
            return f"no runner: the settings do not read ({exc})", None
        if not fresh.runner.pools:
            return NO_POOLS, None
        if problem := token_problem(fresh):
            return f"no runner: {problem}", None
        return "", {API_URL_VAR: fresh.api_url, DEV_CHECKOUT_VAR: str(self._checkout)}
