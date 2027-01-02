---
status: accepted, its daily budget consequence superseded by 2027-01-02-the-daily-budget-counts-only-what-is-billed-per-call.md
---

# A cost no harness reports is estimated from a price table

Supersedes [An unknown cost is NULL, never 0 and never estimated](2026-11-27-unknown-cost-is-null.md). A cost a harness
reports is still recorded as reported, and an unknown cost is still NULL, never 0. What changes is Codex, which reports
tokens and never a price: fact estimates its cost from the tokens and a table of OpenAI's published API prices kept in
fact's code. It is stored and shown like any other cost, with no mark. A model that is not in the table keeps an unknown
cost.

Without a cost, a comparison of Codex with Claude Code says nothing about money, and a run's total and a project's daily
budget leave Codex out. The estimate means the same as Claude Code's own figure, which is at API prices even on a
subscription.

## Considered Options

- **Keep it unknown.** Rejected: every Codex step would be unknown forever, not only the sessions cut short the first
  decision was about.
- **Read prices from a public list at run time** (LiteLLM's, OpenAI's page). Rejected: a run would depend on a download,
  and a figure could change with no change in fact.

- **Mark an estimated cost, in the data and the UI.** Rejected: Claude Code's figure on a subscription is an estimate at
  API prices too, so the mark would add clutter and tell the reader nothing.

## Consequences

- The table is maintained by hand: a price change or a new model is an edit of fact. A stored cost is never computed
  again, so it keeps the price of its day. The step keeps its tokens, by type, and the model served, so a wrong price
  can be corrected from them later, except for calls billed at long context rates, which are not stored one by one.
- An estimate counts in totals, comparisons and the daily budget like a reported cost.
- Claude Code's cost is never estimated, a session cut short included.
