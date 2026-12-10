"""
Which pools a runner on this machine serves (`runner.pools` of the factory settings; `fact runner --pool --token`).

Runner-local: only `fact runner` and the runner processes it starts read it, never the API or the control worker.
"""

import os

from fact.core.pools import KEY_SEPARATOR, POOL_NAME
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

# a pool a runner serves, `<project>/<pool>`: the project's name (`fact.core.factory_project.PROJECT_NAME`), a pool's
POOL_REF = rf"^[A-Za-z0-9_][A-Za-z0-9._-]*{KEY_SEPARATOR}{POOL_NAME.removeprefix('^')}"


class RunnerPool(BaseModel):
    """
    A pool this machine's runner serves (`fact runner`), with its own pool token and its own slots.

    The token is `token`, or the variable `token_env` names (the environment, else `.env`); with neither the runner
    sends the factory's own credential (locally, `fact dev`'s). Never in `fact.yaml`: `token` comes from `fact runner
    --token` or `FACT_RUNNER__POOLS`, in the environment only.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    pool: str = Field(pattern=POOL_REF)  # `<project>/<pool>`
    slots: int | None = Field(default=None, ge=1)  # None: `fact runner --slots`, else the pool's `max_concurrent_runs`
    token: SecretStr | None = None
    token_env: str | None = Field(default=None, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")  # e.g. FACT_POOL_TOKEN_1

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

    @field_validator("pools")
    @classmethod
    def _unique(cls, pools: list[RunnerPool]) -> list[RunnerPool]:
        refs = [p.pool for p in pools]
        if dupes := sorted({r for r in refs if refs.count(r) > 1}):
            msg = f"a runner serves each pool once: {', '.join(dupes)}"
            raise ValueError(msg)
        return pools
