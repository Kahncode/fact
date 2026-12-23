"""
The secrets a project's harnesses reference, read from its workflow code for Connect a runner.

They are the lines a person puts in the runner's `.env` (`docs/spec/ui-settings.md`, Connect a runner), by
name, never a value: fact stores none.

The API never imports a project's code, nor `fact.sdk`, so this reads each `.fact/workflows/*.py` file's syntax tree:
every `secret("<NAME>")` call, and each harness fact ships by the secret it signs in with (`claude_code()`,
`codex()`, `pi(provider="<provider>")`, as `fact.sdk.harnesses` declares them; `api/tests` keeps the two equal). Code
naming no harness runs the default one, Claude Code (`fact.sdk.step_defaults.HARNESS`). A name built by code this
cannot read is missed: a runner without it says so in its heartbeat (`missing_secrets`), and the step needing it pauses
the pool (`fact.sdk.runner_configuration`).
"""

import ast
from collections.abc import Mapping

CLAUDE_CODE_TOKEN = "CLAUDE_CODE_OAUTH_TOKEN"  # noqa: S105 - a secret's name, never a value
CODEX_KEY = "CODEX_API_KEY"
HARNESS_SECRETS = {"claude_code": CLAUDE_CODE_TOKEN, "codex": CODEX_KEY}
PI = "pi"
SECRET = "secret"  # noqa: S105 - the SDK function a secret is referenced with
# The variable Pi reads each provider's key from, which `pi()` references as the secret of the same name
PI_PROVIDER_KEYS = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "google": "GEMINI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "mistral": "MISTRAL_API_KEY",
    "groq": "GROQ_API_KEY",
    "xai": "XAI_API_KEY",
    "zai": "ZAI_API_KEY",
    "moonshotai": "MOONSHOT_API_KEY",
}


def _called(node: ast.Call) -> str | None:
    """Return the called name: `secret` for `secret(...)` and `sdk.secret(...)`."""
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


def _text(node: ast.expr | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _call_secrets(call: ast.Call) -> tuple[set[str], bool]:
    """Return the secret names one call references, and whether it is a harness fact ships."""
    name = _called(call)
    if name == SECRET:
        found = _text(call.args[0]) if call.args else None
        return ({found} if found else set()), False
    if name in HARNESS_SECRETS:
        return {HARNESS_SECRETS[name]}, True
    if name == PI:
        provider = next((_text(k.value) for k in call.keywords if k.arg == "provider"), None)
        key = PI_PROVIDER_KEYS.get(provider or "")
        return ({key} if key else set()), True
    return set(), False


def referenced_secrets(sources: Mapping[str, str]) -> list[str]:
    """Return the secret names the workflow files' sources (by file name) reference, sorted; none without a file."""
    names: set[str] = set()
    harness = False
    for source in sources.values():
        try:
            tree = ast.parse(source)
        except SyntaxError:  # `fact.sdk.check` reports it
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                found, is_harness = _call_secrets(node)
                names |= found
                harness = harness or is_harness
    if sources and not harness:
        names.add(CLAUDE_CODE_TOKEN)
    return sorted(names)
