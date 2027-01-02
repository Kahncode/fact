# A project's runs use all its pools, by priority

A project's runs go to every pool it declares, the highest `priority` that can take a run first, chosen again at each
grant. Each party that pays for compute or usage, such as a friend lending a machine and a Codex account, gets a pool of
its own. A pool is the unit of payment: its pause is one value written by whoever sees the usage, so two accounts in one
pool would pause each other, and ordering pools rather than machines reuses the pause, the cap and the queue as they
are.

## Considered options

- **Runners ranked within one pool, with a pause per machine.** It keeps one pool per project but splits the pause,
  which is one value per pool on purpose (a stale sender cannot reopen it), and needs a machine-level hold the scheduler
  does not have.
- **Weighted sharing between pools.** It spends every party's capacity at once, while the point is to spend one party's
  before another's.
- **One active pool per project (`runner_pool`).** Declaring several pools then only lets a person switch by hand.

## Consequences

`start_next` works per project over its pools, not per pool. A run moves to another pool only after a long wait tore its
workspace down, never by preemption, and a session resumes there when its harness can, else starts again from the
handoff note.
