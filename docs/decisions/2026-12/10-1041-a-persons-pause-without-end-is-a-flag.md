# A person's pool pause without end is a flag beside a NOT NULL time

**What:** a person's pause (`PUT /api/v1/pools/{project}/{pool}/pause` with no `until`) is stored as
`pool_pauses.no_end` true (a Boolean, NOT NULL, server default false) with `paused_until` set to
`fact.core.pool_pause.NO_END` (9999-01-01 UTC). `PoolPause.paused_until` is None for it in the API's reads, so
`GET /api/v1/pools` and the scheduler preview show `paused_until: null`; `PoolPause.ends()` compares it as later than
any other pause. Migration `b8d0f2a4c6e9` (`runner_connections`) adds `no_end` beside the nullable
`pool_tokens.machine_id` and `runner_heartbeats.version`, `runs`, `missing_secrets`.

**Why:** making `paused_until` nullable alters the column's nullability, which `fact.core.migration_rules` counts as
breaking, and a breaking migration was not allowed. A NOT NULL column with a server default is additive. The far
future time keeps a worker generation that predates the flag seeing the pool paused, rather than reading a null as no
pause.

**Choices:** the flag with a sentinel time over a nullable column (breaking) or a sentinel time alone (it would show a
year 9999 end to people and to the runner's "only later" rule).
