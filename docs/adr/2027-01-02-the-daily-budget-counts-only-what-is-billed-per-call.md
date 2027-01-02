# The daily budget counts only what is billed per call

A project's `budget_usd_per_day` counts sessions on an API key or a provider's key, and scripts' model calls. It leaves
out sessions on a subscription, whose cost is only what the API would have charged. Once it is spent, the harnesses
billed per call are paused until 00:00 UTC, and subscriptions go on.

This supersedes one consequence of [A cost no harness reports is estimated from a price
table](2026-12-27-a-cost-no-harness-reports-is-estimated-from-a-price-table.md): an estimate no longer always counts in
the daily budget, only when its session is billed per call. The rest of that decision stands, and totals and comparisons
still count every cost.

A workflow can go on with an API key, or with Pi, when a subscription runs out. A budget that counted both would be used
up by work that cost nothing, and would stop that work too.

## Considered options

- **Count every cost and stop the whole project** (the previous rule). One simple number, but it cannot limit money in a
  project that also uses a subscription.
- **A limit per key on the runner**, beside its usage reserve. The key's owner would set it, but a runner sees only its
  own sessions, so two machines would each spend it whole.
- **A limit per harness in `project.yaml`**. No YAML file names a harness, and one total is what an owner wants to cap.

## Consequences

- Each step records how its session was paid, or the day's spend could not be told apart.
- A flat plan that signs in with a key counts as money, since nothing tells it from a key billed per call.
