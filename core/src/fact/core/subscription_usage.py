"""
The usage windows of both subscriptions a runner's agents sign in with, each in its provider's own model.

An agent session reports them (`HarnessResult.usage_windows`), those of the account it used, and the runner's usage
watch keeps the last seen of each (`fact.worker.usage_watch`).
"""

from fact.core.claude_usage import ClaudeUsage
from fact.core.codex_usage import CodexUsage
from pydantic import BaseModel, ConfigDict, Field


class SubscriptionUsage(BaseModel):
    model_config = ConfigDict(frozen=True)

    claude: ClaudeUsage = Field(default_factory=ClaudeUsage)
    codex: CodexUsage = Field(default_factory=CodexUsage)

    @property
    def seen(self) -> bool:
        """Whether it holds any window."""
        return bool(self.claude.windows or self.codex.windows)

    def merge(self, newer: SubscriptionUsage) -> SubscriptionUsage:
        """Each account's windows, the newer ones winning."""
        return SubscriptionUsage(claude=self.claude.merge(newer.claude), codex=self.codex.merge(newer.codex))

    def summary(self) -> str:
        """`Claude five_hour 80%, Codex monthly 12%`."""
        claude = [f"Claude {w.name} {w.utilization:.0%}" for w in self.claude.windows]
        return ", ".join([*claude, *(f"Codex {w.name} {w.utilization:.0%}" for w in self.codex.windows)])

    def used_up(self) -> list[str]:
        """Name the windows used up, or already refusing."""
        claude = [f"Claude {w.name}" for w in self.claude.blocked(1.0)]
        return [*claude, *(f"Codex {w.name}" for w in self.codex.used_up())]

    def unknown_warnings(self) -> list[str]:
        """One warning per window fact does not know, so that it gets a reserve of its own."""
        held = "which fact does not know: it has no reserve, and pauses the runner's pools only once it is used up"
        claude = [
            f"warning: Claude reported a usage window `{w.name}`, its length not given, {held}"
            for w in self.claude.windows
            if w.reserve_field is None
        ]
        codex = [
            f"warning: Codex reported a usage window `{w.name}`, {w.minutes} minutes long, {held}"
            for w in self.codex.windows
            if w.reserve_field is None
        ]
        return [*claude, *codex]
