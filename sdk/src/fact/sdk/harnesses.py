"""
Harnesses as values (`docs/spec/09-runners-and-harnesses.md`, Harnesses): what each agent step runs its session with.

```python
from fact.sdk import Agent, Workflow, claude_code, secret

opus = claude_code(model="opus")
glm = claude_code(model="glm-4.6", env={
    "ANTHROPIC_BASE_URL": "https://open.bigmodel.cn/api/anthropic",
    "ANTHROPIC_AUTH_TOKEN": secret("ZAI_API_KEY"),
})

class Standard(Workflow):
    harness = opus                               # the workflow's default
    implement = Agent("Implement", harness=glm)  # a step's own
```

A step's harness wins over its workflow's (`Workflow.harness`), which wins over the SDK's default
(`fact.sdk.step_defaults.HARNESS`, Claude Code as `claude_code()` gives it). A secret is referenced by name
(`secret(name)`): the runner fills it from the environment its pool supplies (its `.env`, the project's Actions secrets
on GitHub runners) when it starts that command, gives it to that command alone and scrubs it from what it stores; a
name it cannot supply refuses the project version on that runner. fact stores no secret.
"""

from collections.abc import Iterable, Mapping

from fact.core.harness_spec import FACT_HARNESS, RESUME, Harness, Secret

CLAUDE_CODE_MODEL = "sonnet"  # `claude_code()`'s model when it names none
CLAUDE_CODE_TOKEN = "CLAUDE_CODE_OAUTH_TOKEN"  # noqa: S105 - the secret's name: its login (`claude setup-token`)
CODEX_KEY = "CODEX_API_KEY"  # the secret's name: the OpenAI API key `codex exec` signs in with


def secret(name: str) -> Secret:
    """Return a reference to the secret `name` of the runner pool's environment, for a harness's `env`."""
    return Secret(secret=name)


def harness(  # noqa: PLR0913 - the value's parts, each a keyword
    *,
    command: Iterable[str],
    env: Mapping[str, str | Secret] | None = None,
    args: Iterable[str] = (),
    model: str | None = None,
    tools: Iterable[str] = (),
    capabilities: Iterable[str] = (),
) -> Harness:
    """
    Return a harness of your own: `command` runs in the sandbox by the harness protocol (`fact.core.harness_protocol`).

    `capabilities` are what it declares it can do: `resume` lets an interactive step, a question's answer and a
    retried session resume the session it started.
    """
    if isinstance(command, str) or isinstance(tools, str) or isinstance(args, str):
        msg = "harness: `command`, `args` and `tools` are lists of strings, such as ['my-agent', '--fact']"
        raise TypeError(msg)
    return Harness(
        command=tuple(command),
        environment=dict(env or {}),
        arguments=tuple(args),
        model=model,
        tools=tuple(tools),
        capabilities=frozenset(capabilities),
    )


def claude_code(
    *,
    model: str | None = CLAUDE_CODE_MODEL,
    tools: Iterable[str] = (),
    args: Iterable[str] = (),
    env: Mapping[str, str | Secret] | None = None,
) -> Harness:
    """
    Return Claude Code, the harness fact ships as `fact-harness claude-code`, on `model`.

    `tools` are the only tools its sessions get, in Claude Code's names and rules (`Read`, `Bash(git:*)`); empty, every
    tool. `env` is added to its own, which signs in with `secret("CLAUDE_CODE_OAUTH_TOKEN")`.
    """
    return harness(
        command=(FACT_HARNESS, "claude-code"),
        env={CLAUDE_CODE_TOKEN: secret(CLAUDE_CODE_TOKEN), **(env or {})},
        args=args,
        model=model,
        tools=tools,
        capabilities=(RESUME,),
    )


def codex(
    *,
    model: str | None = None,
    tools: Iterable[str] = (),
    args: Iterable[str] = (),
    env: Mapping[str, str | Secret] | None = None,
) -> Harness:
    """
    Return Codex, the harness fact ships as `fact-harness codex` (`codex exec`), on `model` (None: Codex's default).

    Codex takes no list of tools: a value listing `tools` runs in Codex's `read-only` sandbox, `workspace-write` when
    they include `apply_patch`, with web search only when they include `web_search`; empty, its sandbox is off in a
    container and `workspace-write` on the runner's own machine. `args` are added to `codex exec`'s own (a sandbox of
    your own: `["-c", 'sandbox_mode="workspace-write"']`). `env` is added to its own, which signs in with
    `secret("CODEX_API_KEY")`. A session it saved resumes in a fresh workspace, so it declares `resume`.
    """
    return harness(
        command=(FACT_HARNESS, "codex"),
        env={CODEX_KEY: secret(CODEX_KEY), **(env or {})},
        args=args,
        model=model,
        tools=tools,
        capabilities=(RESUME,),
    )
