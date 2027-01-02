# fact-harness

The coding agents fact ships, each run as a program in a run's sandbox by the harness protocol: `fact-harness
claude-code`, `codex` and `pi`. `python -m fact.harness.cli <name>` is the same command.

- The protocol, how a runner starts it, sessions: [docs/as-built/harnesses.md](../docs/as-built/harnesses.md).
- What each adapter does: [docs/as-built/harness-adapters.md](../docs/as-built/harness-adapters.md).

## Rules

- The package depends on `fact.core` alone, and no factory package imports it (`uv run lint-imports --no-cache
  pyproject.toml importlinter-cycles.toml`).
- An adapter reports only what its agent's CLI reported. An unknown cost, version or model is None, never a guess or
  a 0. The one estimate is Codex's cost, from the price table kept by hand in `codex/prices.py`
  ([why](../docs/adr/2026-12-27-a-cost-no-harness-reports-is-estimated-from-a-price-table.md)).
- A live agent is asked to stop, never killed by the pid its record names.
- A new native line is translated, dropped as known noise, or reported once as an `unknown` notice. Never ignore it
  silently.
- A change to the protocol changes the SDK snapshot ([sdk/README.md](../sdk/README.md)).

## Tests

```bash
uv run pytest harness/tests
```

Tests replay recorded streams (`tests/fixtures/*.jsonl`) through fake CLIs (`tests/fixtures/fake_*.py`), with no
network. `test_codex_live.py` runs the real `codex` against a local stand-in for its API, and is skipped where `codex`
is not installed.

To record a Claude Code stream again, run it once on a trivial prompt. Strip local paths and your own tool, plugin and
MCP lists from its `init` line before committing it.

## Manual check

This runs a real harness on a prompt in a temporary folder and prints its exit code, its stderr and its result. The
agent's CLI must be on `PATH` and signed in.

```bash
uv run python -m fact.harness.manual "reply with OK" --model haiku
```

`--harness codex` runs Codex instead.
