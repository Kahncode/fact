"""`fact runner`'s `--api`, `--pool` and `--token`: the settings a runner joins its pools with."""

from fact.core.runner_settings import RunnerPool
from fact.core.settings import Settings
from pydantic import SecretStr, ValidationError


def with_credential(settings: Settings, api: str | None, pools: list[str], tokens: list[str]) -> Settings:
    """
    Return the settings with `--api` as `api.url` and each `--pool` (with its `--token`) in `runner.pools`.

    `ValueError` for tokens not one per pool, or a pool not `<project>/<pool>`. A pool named here with a token replaces
    its entry's token; without one it keeps its entry's (its `token_env`); either keeps how the entry runs the pool
    (`type`, limits, slots). The others stay when they have a token: one without (such as `fact.yaml`'s entry of a
    factory pool, whose token only `fact dev` makes) is dropped, so it does not stop the runner serving the named ones.
    """
    if tokens and len(tokens) != len(pools):
        msg = f"{len(tokens)} --token for {len(pools)} --pool: give one token per pool, in the same order"
        raise ValueError(msg)
    update: dict[str, object] = {}
    if api is not None:
        update["api"] = settings.api.model_copy(update={"url": api})
    if pools:
        existing = {e.pool: e for e in settings.runner.pools}
        try:
            named = [_named(p, existing.get(p), SecretStr(tokens[i]) if tokens else None) for i, p in enumerate(pools)]
        except ValidationError as exc:
            msg = f"--pool names a pool as <project>/<pool>: {', '.join(pools)}"
            raise ValueError(msg) from exc
        kept = [e for e in settings.runner.pools if e.pool not in set(pools) and e.pool_token() is not None]
        update["runner"] = settings.runner.model_copy(update={"pools": [*kept, *named]})
    return settings.model_copy(update=update) if update else settings


def _named(pool: str, entry: RunnerPool | None, token: SecretStr | None) -> RunnerPool:
    """Return the entry of a `--pool`: its settings' entry (or a new one), with `token` when the command line has one."""
    if entry is None:
        return RunnerPool(pool=pool, token=token)
    return entry if token is None else entry.model_copy(update={"token": token, "token_env": None})
