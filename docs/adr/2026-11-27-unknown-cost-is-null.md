---
status: superseded by 2026-12-27-a-cost-no-harness-reports-is-estimated-from-a-price-table.md
---

# An unknown cost is NULL, never 0 and never estimated

A harness prices a session only in its final message, so a session cut short has tokens but no cost. fact stores that
cost as NULL and counts such steps apart. A 0 would read as free, and an estimate would need a price table of our own
that drifts from the provider's; a figure that was never reported cannot be recovered later.
