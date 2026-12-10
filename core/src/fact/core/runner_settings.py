"""
Which pools a runner on this machine serves and how it runs each (`runner.pools`; `fact runner --pool --token`).

Runner-local: only `fact runner` and the runner processes it starts read it, never the API or the control worker. How a
machine runs a pool (`docker` or `local`) and the sandbox limits are its own (`docs/spec/19-cloud.md`, A runner decides
how it runs a pool), so a project's config never reaches another person's machine.
"""

import os
from typing import Literal, Self

from fact.core.pools import (
    DEFAULT_CPUS,
    DEFAULT_MEMORY,
    DEFAULT_PIDS,
    DOCKER_ONLY_FIELDS,
    KEY_SEPARATOR,
    MEMORY,
    POOL_NAME,
    RUNNER_POOLS,
    RunnerPoolSettings,
)
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

RunType = Literal["docker", "local"]  # how a runner runs a pool: one hardened container per run, or on the host

# a pool a runner serves, `<project>/<pool>`: the project's name (`fact.core.factory_project.PROJECT_NAME`), a pool's
POOL_REF = rf"^[A-Za-z0-9_][A-Za-z0-9._-]*{KEY_SEPARATOR}{POOL_NAME.removeprefix('^')}"


class RunnerPool(BaseModel):
    """
    A pool this machine's runner serves (`fact runner`), with its own pool token, its own slots and how it runs it.

    `type`: `docker` (one hardened container per run, with the limits `memory`, `cpus`, `pids` and the extra
    `docker run` arguments `run_args`) or `local` (on the host, no sandbox), where setting a limit is refused.
    The token is `token`, or the variable `token_env` names (the environment, else `.env`); with neither the runner
    sends the factory's own credential (locally, `fact dev`'s). Never in `fact.yaml`: `token` comes from `fact runner
    --token` or `FACT_RUNNER__POOLS`, in the environment only.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    pool: str = Field(pattern=POOL_REF)  # `<project>/<pool>`
    slots: int | None = Field(default=None, ge=1)  # None: `fact runner --slots`, else 1
    token: SecretStr | None = None
    token_env: str | None = Field(default=None, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")  # e.g. FACT_POOL_TOKEN_1
    type: RunType = "docker"
    memory: str = Field(default=DEFAULT_MEMORY, pattern=MEMORY)  # `docker run --memory`
    cpus: float = Field(default=DEFAULT_CPUS, gt=0)  # `docker run --cpus`
    pids: int = Field(default=DEFAULT_PIDS, ge=1)  # `docker run --pids-limit`
    run_args: list[str] = []  # after fact's own `docker run` arguments, before the workflow's

    @model_validator(mode="after")
    def _limits_only_on_docker(self) -> Self:
        if self.type != "docker" and (misplaced := sorted(DOCKER_ONLY_FIELDS & self.model_fields_set)):
            msg = f"runner pool {self.pool}: {', '.join(misplaced)} only for type docker, not {self.type}"
            raise ValueError(msg)
        return self

    def run_as(self, pool: RunnerPoolSettings) -> RunnerPoolSettings:
        """
        Return `pool` (the API's, keyed) as this runner runs it: the entry's type and, for `docker`, its limits.

        A `github` pool is returned as it is: no runner serves it, each run's job runs it.
        """
        if pool.type not in RUNNER_POOLS:
            return pool
        limits = (
            {"memory": self.memory, "cpus": self.cpus, "pids": self.pids, "run_args": list(self.run_args)}
            if self.type == "docker"
            else {
                f: RunnerPoolSettings.model_fields[f].get_default(call_default_factory=True) for f in DOCKER_ONLY_FIELDS
            }
        )
        return pool.model_copy(update={"type": self.type, **limits})  # keyed: its name holds the separator

    def env_entry(self) -> dict[str, object]:
        """
        Return the entry for a runner process this one starts (`runner_env`), but its token.

        How it runs the pool goes only when set, so a runner of an older version, which knows no `type`, still reads
        an entry that leaves them to their defaults.
        """
        fields = {"pool", "slots"} | (self.model_fields_set & ({"type"} | DOCKER_ONLY_FIELDS))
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

    `pools`: the pools it serves, each with its token and slots, so one machine serves several projects without their
    runs sharing slots. Empty: every pool the API lets its credential serve but `github` ones (the runner `fact dev`
    starts, with the factory's credential: the factory's pool and every local project's).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    pools: list[RunnerPool] = []

    def entry(self, pool: str) -> RunnerPool | None:
        """Return the entry of `pool` (`<project>/<pool>`); None when the runner serves it without one."""
        return next((e for e in self.pools if e.pool == pool), None)

    @field_validator("pools")
    @classmethod
    def _unique(cls, pools: list[RunnerPool]) -> list[RunnerPool]:
        refs = [p.pool for p in pools]
        if dupes := sorted({r for r in refs if refs.count(r) > 1}):
            msg = f"a runner serves each pool once: {', '.join(dupes)}"
            raise ValueError(msg)
        return pools
