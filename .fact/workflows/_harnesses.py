"""The harnesses fact's workflows run on: Claude Code or Codex, whichever the machine has (`docs/spec/standard-workflow.md`)."""

from fact.sdk import claude_code, codex, first_usable

OPUS = claude_code(model="opus")  # the default on Claude Code, named: `claude_code()` is sonnet
SONNET = claude_code(model="sonnet")
ASTRA = codex(model="gpt-6.3-astra")  # the default on Codex
SOL = codex(model="gpt-6.2-sol")
OPUS_OR_ASTRA = first_usable([OPUS, ASTRA])  # a list: a run goes only to a runner pool that has one of them
