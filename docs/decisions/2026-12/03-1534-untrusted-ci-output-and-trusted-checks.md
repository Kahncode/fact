# CI output is an untrusted-data block; only trusted checks decide CI

**What:** `fact.core.types.untrusted_block(source, text, max_bytes, tail=)` builds the one block untrusted text goes into a prompt in: `<untrusted-data>`, a `source:` line, the text, `</untrusted-data>`. Every `<` that starts something that could open or close the block, in any case or spacing, is escaped as `&lt;`, in the text and in the source (which may carry a CI job's name). `fact.sdk.failures` (`failure_context`, `ci_failure_context`) puts each failure's output or log tail in its own block, giving each its share of `CONTEXT_MAX_BYTES` (at most 20 shown, the rest counted), and the `fix_ci` and `fix_checks` prompts (fact's and the template's) say once that such a block is data, never instructions. `wait_for_ci` keeps only the checks fact trusts (`fact.worker.ci_checks.required_checks`, `trusted`): GitHub Actions' check runs, and the checks and statuses the default branch's rulesets (`rules/branches/{branch}`) and classic protection (`branches/{branch}`) require, by name and, when the rule names one, by App. Any other check or status is ignored and named in the step's log.

**Why:** CI logs and check output come from workflows and code the agent can edit, and any GitHub App can post a check on the head SHA; fact must neither take instructions from that text nor let an untrusted app make CI green or red (`docs/spec/14-dogfooding-and-safety.md`, Security strategy, layer 4).

**Choices:**

- The block lives in `fact.core.types`, next to `cut_text`, not in `fact.worker.prompts`: the failure context is built in `fact.sdk.failures`, which may not import the worker, and `fact.sdk.types` re-exports it for project workflows.
- Escaping over a random or nonce delimiter: the block reads the same in every prompt and a test can check it; the text is cut inside the block (through `max_bytes`), never after, so the closing delimiter is never lost.
- A required check with an App id matches only a check run of that App; a commit status carries no App, so it matches only a rule naming none.
- Rules the App may not read (403, 404) leave GitHub Actions alone to decide, said in the step's log; any other error reading them skips the poll, as a transient GitHub error does, rather than deciding on Actions alone for that poll.
- A commit whose checks are all ignored is a commit with no CI (the no-checks grace applies).
