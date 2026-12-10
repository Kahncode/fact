# Pools keyed by their project, one owner each, a runner serving several

**What:** a pool is keyed `<project>/<pool>` (`fact.core.pools.pool_key`) in `pool_pauses`, `runner_heartbeats`,
`pool_tokens`, `RunInput.runner_pool` and the scheduler. Queue and file names use the slug `<project>.<pool>`
(`pool_slug`): `runner-<project>.<pool>`, `runner-<project>.<pool>-<machine>`, `past-cap-<project>.<pool>`, slot files
`<generation>-<project>.<pool>.json`. A pool name has no dot, so a slug splits at its last one. Each project declares
its pools under `pools` in `.fact/project.yaml` (none declared means one `local` pool), and `runner_pool` must name one
of them. A pool's `blocks` may name only its own owner's pools. `fact.yaml` keeps only the factory's own pools
(`_factory/<pool>`), and `factory.runner_pool` must name one of them.

A runner holds one token per pool. It sends the first as `Authorization: Bearer` and the rest comma-separated in
`X-Fact-Pool-Tokens` (at most 50), and one invalid token refuses the call. The caller's pools are a set
(`Caller.pools`). A run is reachable when its pool's key is in that set and its project owns the pool.

The runner learns what each pool is from the new `GET /api/v1/runner/pools` (the key, project and settings), and
`fact.worker.runner_pools.RunnerPools` gives each pool its own `Slots`. Its pools come from `runner.pools` (`pool`,
`slots`, `token` or `token_env`; `FACT_RUNNER__POOLS`, which `runner_env` passes to each pinned runner) and the
`--pool` / `--token` pairs. With none named, it serves every pool its credential may serve except `github` ones, and
reads them again each config round. This is the runner `fact dev` starts, on the factory's credential.

Pool token routes move to `/api/v1/pools/{project}/{pool}/tokens[/{id}]` with policy `project(admin)`. A role on the
internal `_factory` never counts, so only a factory admin manages the factory's pool. A project's own list is the new
`GET /api/v1/pools/{project}`. The pause routes are `/api/v1/pools/{project}/{pool}/pause`, and clearing a pause stays a
factory admin's.

**Why:** no pool should serve two owners, and a token of one project's pool must never reach another's runs. Keying by
owner everywhere gives both. It also lets one machine serve several projects without their runs sharing slots or a
token.

**Choices:**
- The key uses `/`, which `<project>/<pool>` paths and the check's messages read naturally.
- The slug uses `.`, which Temporal queue names and file names accept.
- A second header was chosen over one Bearer holding several tokens, so the single-token case is unchanged.
- There is no migration. Rows keyed by an old bare name (a pause, a heartbeat, a token) no longer match any pool, so
  tokens are made again per keyed pool (`docs/deploy.md`, step 10).
- `pool_token` / `FACT_POOL_TOKEN` are removed in favour of `runner.pools`, with no compatibility kept.
- The runner always builds the factory's light image on a `docker` pool. Every runner serves the factory's version on
  every pool it serves (AI edit), and the old settings condition no longer applies.
