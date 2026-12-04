# Codex as a harness fact ships

**What:** `fact-harness codex` (`fact.harness.codex`) runs `codex exec --json --skip-git-repo-check`, resumes with `codex exec resume <id>`, keeps `CODEX_HOME` at `.codex-home` under the workspace root and signs in with `CODEX_API_KEY`; `codex(model=, tools=, args=, env=)` in `fact.sdk` returns it with `secret("CODEX_API_KEY")` and the `resume` capability; the stock `light` image installs `@openai/codex`. fact's version moves to 0.13.1 (an added SDK function).

**Why:** the spec names Codex among the harnesses fact ships. Resume is declared because a session whose only file (its rollout) is put back at the same path in a fresh workspace resumes with its context, checked against the real CLI (0.174.0) and a stand-in Responses API in `harness/tests/test_codex_live.py`, skipped where `codex` is not installed.

**Choices:**
- The answer schema is rewritten to strict form (every property required, optional ones nullable, no others allowed): Codex sends `--output-schema` with `strict: true`, which refuses fact's base schema (optional `blocker`, `question`, `retryable`) as it is. The nulls are dropped from the answer and the runner validates it against the step's own schema.
- Codex takes no tool list, so `tools` choose its sandbox: `read-only`, `workspace-write` with `apply_patch`, web search only with `web_search`. Arguments naming a sandbox win, then a permission mode that is one of Codex's modes. The default is `danger-full-access` in a container and `workspace-write` on the runner's own machine, which refuses full access, as Claude Code's adapter refuses `bypassPermissions` there. `--sandbox` in the arguments becomes `-c sandbox_mode=...`, since `exec resume` takes no `--sandbox`.
- Turns (model calls) and peak context come from the session file's `token_count` records: the `exec` events carry only the totals. Tokens come from the last `turn.completed.usage`. Cost stays NULL.
- A usage limit's reset is left unknown: Codex gives it only in a local-time sentence ("try again at Jan 1st, 2030 12:00 AM"). `max_turns` is not applied: Codex has no turn limit.
- `CODEX_HOME` is in the workspace on every pool, the runner's own machine included, so no session reads that machine's Codex login or config: `codex()` signs in with its key everywhere.
