"""
Which pools a runner on this machine serves and how it runs each (`runner.pools`; `fact runner --pool --token`).

Runner-local: only `fact runner` and the runner processes it starts read it, never the API or the control worker. How a
machine runs a pool (`docker` or `local`) and the sandbox limits are its own (`docs/spec/runner-pools.md`, A runner
decides how it runs a pool), so a project's config never reaches another person's machine.
"""

import os
from collections.abc import Sequence
from typing import Literal, Self

from fact.core.pools import KEY_SEPARATOR, POOL_NAME
from fact.core.sandbox_args import RefusedArg, SandboxLimits, refused_sandbox_args
from fact.core.sandbox_contract import HARNESS_CLIS
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

RunType = Literal["docker", "local"]  # how a runner runs a pool: one hardened container per run, or on the host
MEMORY = r"^[0-9]+[bkmgBKMG]?$"  # a container's `docker run --memory`, such as `8g`
DEFAULT_MEMORY, DEFAULT_CPUS, DEFAULT_PIDS = "8g", 4, 4096  # a `docker` run's limits unless its runner says others
DOCKER_ONLY_FIELDS = frozenset(
    {"memory", "cpus", "pids", "run_args", "allow_unsafe_sandbox_args"}
)  # the run's container: `docker` only

# a pool a runner serves, `<project>/<pool>`: the project's name (`fact.core.factory_project.PROJECT_NAME`), a pool's
POOL_REF = rf"^[A-Za-z0-9_][A-Za-z0-9._-]*{KEY_SEPARATOR}{POOL_NAME.removeprefix('^')}"


class RunnerPool(BaseModel):
    """
    A pool this machine's runner serves (`fact runner`), with its own pool token and how it runs it.

    `type`: `docker` (one hardened container per run, with the limits `memory`, `cpus`, `pids` and the extra
    `docker run` arguments `run_args`) or `local` (on the host, no sandbox), where setting a limit is refused.
    A workflow's `sandbox_args` that weaken the isolation are refused (`fact.core.sandbox_args`) unless the pool's owner
    allows them, `allow_unsafe_sandbox_args`: a project's config never opens the machine by itself.
    The token is `token`, or the variable `token_env` names (the environment, else `.env`): a runner always presents
    its pools' tokens, never the factory's own credential (`fact dev` makes the factory's pools' tokens for the runner
    it starts, `fact.cli.dev_pool_tokens`). Never in `fact.yaml`: `token` comes from `fact runner --token` or
    `FACT_RUNNER__POOLS`, in the environment only.

    A GitHub runners job runs its run's container as a default entry does (`docker`, fact's default limits).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    pool: str = Field(pattern=POOL_REF)  # `<project>/<pool>`
    token: SecretStr | None = None
    token_env: str | None = Field(default=None, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")  # e.g. FACT_POOL_TOKEN_1
    type: RunType = "docker"
    memory: str = Field(default=DEFAULT_MEMORY, pattern=MEMORY)  # `docker run --memory`
    cpus: float = Field(default=DEFAULT_CPUS, gt=0)  # `docker run --cpus`
    pids: int = Field(default=DEFAULT_PIDS, ge=1)  # `docker run --pids-limit`
    run_args: list[str] = []  # after fact's own `docker run` arguments, before the workflow's
    allow_unsafe_sandbox_args: bool = False  # the owner lets a workflow's `sandbox_args` weaken the isolation

    @model_validator(mode="after")
    def _limits_only_on_docker(self) -> Self:
        if self.type != "docker" and (misplaced := sorted(DOCKER_ONLY_FIELDS & self.model_fields_set)):
            msg = f"runner pool {self.pool}: {', '.join(misplaced)} only for type docker, not {self.type}"
            raise ValueError(msg)
        return self

    @property
    def name(self) -> str:
        """The pool's key, `<project>/<pool>`: what a queue, a slot file and a cache volume are named by."""
        return self.pool

    def refused_sandbox_args(self, sandbox_args: Sequence[str]) -> list[RefusedArg]:
        """Return the workflow arguments this pool's runner refuses: none when its owner allows them all."""
        if self.allow_unsafe_sandbox_args:
            return []
        return refused_sandbox_args(sandbox_args, SandboxLimits(self.memory, self.cpus, self.pids))

    def env_entry(self) -> dict[str, object]:
        """
        Return the entry for a runner process this one starts (`runner_env`), but its token.

        How it runs the pool goes only when set, so a runner of an older version, which knows no `type`, still reads
        an entry that leaves them to their defaults.
        """
        fields = {"pool"} | (self.model_fields_set & ({"type"} | DOCKER_ONLY_FIELDS))
        return self.model_dump(mode="json", include=fields)

    def pool_token(self) -> SecretStr | None:
        """Return the pool's token: `token`, else the value of `token_env` (environment first, then `.env`)."""
        if self.token is not None or self.token_env is None:
            return self.token
        from fact.core.settings import dotenv_values_here  # noqa: PLC0415 - `fact.core.settings` imports this module

        value = os.environ.get(self.token_env) or dotenv_values_here().get(self.token_env)
        return SecretStr(value) if value else None


class RunnerSettings(BaseModel):
    """
    What a runner on this machine serves (`fact runner`; runner-local, never read by the API or the control worker).

    `slots`: how many runs the machine takes at once, shared fairly by every pool it serves
    (`fact.worker.machine_slots`). `pools`: the pools it serves, each with its token. It serves exactly these (and those
    `fact runner --pool` names): empty, it serves none. `harnesses`: those fact ships that it runs, as ticked in
    `fact runner join`, whose sign-ins its heartbeat says (`fact.worker.secrets.sign_ins_held`).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    slots: int | None = Field(default=None, ge=1)  # None: 1; `fact runner --slots` wins
    pools: list[RunnerPool] = []
    harnesses: list[str] | None = None  # by name (`claude-code`); None: never asked, so those it can sign in

    @field_validator("harnesses")
    @classmethod
    def _shipped(cls, harnesses: list[str] | None) -> list[str] | None:
        if unknown := sorted({*(harnesses or [])} - HARNESS_CLIS.keys()):
            msg = f"unknown harness {', '.join(unknown)}: fact ships {', '.join(HARNESS_CLIS)}"
            raise ValueError(msg)
        return harnesses

    def entry(self, pool: str) -> RunnerPool | None:
        """Return the entry of `pool` (`<project>/<pool>`); None when it has none (a bare `--pool` of the worker)."""
        return next((e for e in self.pools if e.pool == pool), None)

    @field_validator("pools")
    @classmethod
    def _unique(cls, pools: list[RunnerPool]) -> list[RunnerPool]:
        refs = [p.pool for p in pools]
        if dupes := sorted({r for r in refs if refs.count(r) > 1}):
            msg = f"a runner serves each pool once: {', '.join(dupes)}"
            raise ValueError(msg)
        return pools
