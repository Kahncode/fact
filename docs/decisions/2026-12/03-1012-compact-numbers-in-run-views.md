# Compact numbers in per-run views too

**What:** extends `02-2300-compact-aggregate-figures.md` (`docs/spec/11-ui-and-notifications.md`, Compact numbers). `CompactNumber` now also shows the run page's usage tables (`web/src/components/run/usage-tables.tsx`: turns, peak context, uncached input, cache read and write, output, per step, total and per harness and model), the step panel's Cost section (`step-panel.tsx`: tokens in and out, cache read and write, turns, peak context) and the transcript answer card's usage line (`transcript-items.tsx`: tokens in and out, turns). Costs in those views stay `formatUsd`: a per-run cost is under $1,000, where `CompactNumber`'s text would be the same.

**Why:** a run's token counts reach millions (cache reads above all), so the per-run tables showed the long strings compact numbers were made to remove, and the same figure read `1.2M` on Insights and `1,234,567` on the run page. The exact value is still one hover or one Tab away, which is enough for the audit view.

**Choices:** the files edited view keeps exact line counts: its counts are lines, not tokens, are rarely over 1,000, and each sits inside a row button, where a focusable tooltip target would be a control inside a control.
