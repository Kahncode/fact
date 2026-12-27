"""
The harnesses fact ships, as `fact runner join` sets a machine up for them: installs, sign-in and secrets.

Each has its official one-line install, run only once the person agrees, and what it signs in with, a subscription or
an API key (`fact.sdk.harnesses` names them). A `docker` pool's harnesses are in its sandbox image, so only Claude Code is
installed there, to make its token, and Codex to sign in with a ChatGPT plan (`fact.cli.codex_login`); a `local` pool
runs them on the machine.
"""

import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

CLAUDE_TOKEN = "CLAUDE_CODE_OAUTH_TOKEN"  # noqa: S105 - a secret's name, never a value
CLAUDE_KEY = "ANTHROPIC_API_KEY"
CODEX_LOGIN = "codex/auth.json"  # in the runner home: a ChatGPT plan's login, which Codex refreshes
CODEX_KEY = "CODEX_API_KEY"
PI_PROVIDERS = {  # the secret Pi reads for each model provider, and the provider's name
    "OPENROUTER_API_KEY": "OpenRouter",
    "ANTHROPIC_API_KEY": "Anthropic",
    "OPENAI_API_KEY": "OpenAI",
    "GEMINI_API_KEY": "Google",
    "DEEPSEEK_API_KEY": "DeepSeek",
    "MISTRAL_API_KEY": "Mistral",
    "GROQ_API_KEY": "Groq",
    "XAI_API_KEY": "xAI",
    "ZAI_API_KEY": "Z.ai",
    "MOONSHOT_API_KEY": "Moonshot AI",
}
LOCAL_BIN = Path(".local") / "bin"  # in the user's home: where each installer puts its command


@dataclass(frozen=True)
class Harness:
    """A coding agent fact runs: its command, its official install and what it signs in with."""

    id: str
    name: str
    command: str
    install_unix: str  # a shell line, as its vendor gives it
    install_windows: str  # a PowerShell line
    api_keys: tuple[str, ...]  # the secrets that are an API key of it: one, or one per model provider
    subscription: str = ""  # its subscription's secret or login file; "": it takes none

    def install_line(self, platform: str = sys.platform) -> str:
        return self.install_windows if platform == "win32" else self.install_unix


CLAUDE = Harness(
    "claude-code",
    "Claude Code",
    "claude",
    "curl -fsSL https://claude.ai/install.sh | bash",
    "irm https://claude.ai/install.ps1 | iex",
    (CLAUDE_KEY,),
    CLAUDE_TOKEN,
)
CODEX = Harness(
    "codex",
    "Codex",
    "codex",
    "curl -fsSL https://chatgpt.com/codex/install.sh | CODEX_NON_INTERACTIVE=1 sh",
    "irm https://chatgpt.com/codex/install.ps1 | iex",
    (CODEX_KEY,),
    CODEX_LOGIN,
)
PI = Harness(
    "pi",
    "Pi",
    "pi",
    "curl -fsSL https://pi.dev/install.sh | sh",
    "irm https://pi.dev/install.ps1 | iex",
    tuple(PI_PROVIDERS),
)
HARNESSES = (CLAUDE, CODEX, PI)


def secret_problem(name: str) -> Callable[[str], str]:
    """Return what says why a value cannot be the secret `name`, from its form alone; nothing typed leaves it out."""

    def problem(value: str) -> str:
        if not value:
            return ""
        if any(c.isspace() for c in value):
            return "It holds a space or a line break: paste it again, on one line"
        if name == CLAUDE_TOKEN and not value.startswith("sk-ant-oat"):
            return "A Claude token starts with sk-ant-oat: paste the one `claude setup-token` printed"
        return ""

    return problem


def find(command: str) -> str | None:
    """Return the path of `command`, also where its installer puts it before a new terminal's `PATH` has it."""
    return shutil.which(command) or shutil.which(command, path=str(Path.home() / LOCAL_BIN))


def _run(argv: Sequence[str], env: Mapping[str, str] | None = None) -> int:
    """
    Run `argv` in this terminal, `env` over this process's environment; return its exit code.

    It runs in the user's home, never the folder the person is in: after `su`, the account may not be able to read that
    one, and an installer that calls `find` then fails.
    """
    try:
        return subprocess.run(  # noqa: S603 - an argument list
            list(argv), check=False, cwd=Path.home(), env={**os.environ, **(env or {})}
        ).returncode
    except OSError:
        return 127


RUN: Callable[..., int] = _run  # in this terminal, as the person would; tests put a stand-in here


def install(harness: Harness, platform: str = sys.platform) -> bool:
    """Run the harness's official installer in this terminal; return whether its command is there afterwards."""
    line = harness.install_line(platform)
    if platform == "win32":
        RUN(["powershell", "-ExecutionPolicy", "ByPass", "-Command", line])
    else:
        RUN(["sh", "-c", line])
    folder = str(Path.home() / LOCAL_BIN)
    if folder not in os.environ.get("PATH", "").split(os.pathsep):  # the runner's service keeps this PATH
        os.environ["PATH"] = os.pathsep.join([folder, os.environ.get("PATH", "")])
    return find(harness.command) is not None


def make_claude_token() -> bool:
    """Run `claude setup-token` in this terminal, which prints the token to paste; return whether it ran."""
    command = find(CLAUDE.command)
    return command is not None and RUN([command, "setup-token"]) == 0
