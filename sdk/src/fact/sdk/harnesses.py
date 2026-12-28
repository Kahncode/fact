"""
Harnesses as values (`docs/spec/harnesses.md`, Harnesses): what each agent step runs its session with.

```python
from fact.sdk import Agent, Workflow, claude_code, pi, secret

opus = claude_code(model="opus")
glm = claude_code(model="glm-4.6", env={
    "ANTHROPIC_BASE_URL": "https://open.bigmodel.cn/api/anthropic",
    "ANTHROPIC_AUTH_TOKEN": secret("ZAI_API_KEY"),
})
kimi = pi(provider="openrouter", model="moonshotai/kimi-k2")  # `pi()`: OpenRouter's router for coding agents

class Standard(Workflow):
    harness = opus                               # the workflow's default
    implement = Agent("Implement", harness=glm)  # a step's own
    review = Agent("Review", harness=kimi)
```

A step's harness wins over its workflow's (`Workflow.harness`), which wins over the SDK's default
(`fact.sdk.step_defaults.HARNESS`, Claude Code as `claude_code()` gives it). A secret is referenced by name
(`secret(name)`): the runner fills it from the environment its pool supplies (its `.env`, the project's Actions secrets
on GitHub runners) when it starts that command, gives it to that command alone and scrubs it from what it stores; a
name it cannot supply pauses the pool when the session starts (`fact.sdk.runner_configuration`). fact stores no secret.

Claude Code and Codex sign in with a subscription or an API key (`Harness.sign_ins`): the subscription when the machine
holds both. A value whose `env` sets a sign-in variable itself signs in with that alone. A step's `harness=` also takes
a chooser, which picks one from what the machine has (`fact.sdk.run_machine`).
"""

from collections.abc import Iterable, Mapping

from fact.core.harness_spec import (
    FACT_HARNESS,
    HARNESS_LOGINS,
    INSTRUCTIONS,
    LIVE_SESSION,
    PREPARE,
    RESUME,
    STEER,
    Harness,
    LoginFile,
    Secret,
)

CLAUDE_CODE_MODEL = "sonnet"  # `claude_code()`'s model when it names none
CLAUDE_CODE_TOKEN = "CLAUDE_CODE_OAUTH_TOKEN"  # noqa: S105 - the secret's name: its login (`claude setup-token`)
CLAUDE_CODE_KEY = "ANTHROPIC_API_KEY"  # the secret's name: the Anthropic API key, billed per call
CLAUDE_CODE_GATEWAY_TOKEN = "ANTHROPIC_AUTH_TOKEN"  # noqa: S105 - the variable another endpoint's key goes in
CODEX_LOGIN = HARNESS_LOGINS["codex"]  # a ChatGPT plan's login, in the runner home
CODEX_KEY = "CODEX_API_KEY"  # the secret's name: the OpenAI API key `codex exec` signs in with
PI_PROVIDER = "openrouter"  # `pi()`'s provider and model when it names neither
PI_MODEL = "openrouter/auto-code"  # OpenRouter's router for coding agents, which picks a model for each request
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


def secret(name: str) -> Secret:
    """Return a reference to the secret `name` of the runner pool's environment, for a harness's or a `Script`'s `env`."""
    return Secret(secret=name)


def _signing_in(
    env: Mapping[str, str | Secret] | None, sign_ins: tuple[Secret | LoginFile, ...], *others: str
) -> tuple[dict[str, str | Secret], tuple[Secret | LoginFile, ...]]:
    """
    Return a shipped harness's environment and sign-ins: `sign_ins`, unless `env` sets one's variable or one of `others`.

    It then signs in with that alone: the variables it does not set are emptied, so none the machine has wins over it.
    """
    own = dict(env or {})
    names = [s.secret for s in sign_ins if isinstance(s, Secret)]
    if not own.keys() & {*names, *others}:
        return own, sign_ins
    return {**dict.fromkeys(names, ""), **own}, ()


def harness(  # noqa: PLR0913 - the value's parts, each a keyword
    *,
    command: Iterable[str],
    env: Mapping[str, str | Secret] | None = None,
    args: Iterable[str] = (),
    model: str | None = None,
    provider: str | None = None,
    tools: Iterable[str] = (),
    capabilities: Iterable[str] = (),
    label: str | None = None,
    icon: str | None = None,
    sign_ins: Iterable[Secret | LoginFile] = (),
) -> Harness:
    """
    Return a harness of your own: `command` runs in the sandbox by the harness protocol (`fact.core.harness_protocol`).

    `provider` names who serves `model`, which the step records and shows beside it; the command is not told.

    `label` and `icon` are how a chat's model picker shows it (`Interactive(choices=...)`): its name and a generic icon
    when unset; `icon` names one the UI draws (`claude`, `openai`), an unknown name the generic one.

    `capabilities` are what it declares it can do: `resume` lets an interactive step, a question's answer and a
    retried session resume the session it started; `live_session` asks it to keep an interactive step's agent alive
    between turns (`HarnessRequest.keep_alive_s`, `fact.core.live_sessions`); `steer` gives every other session a
    person's instructions while it runs (`fact.core.harness_protocol.STEERING_ENV`); `prepare`, with `live_session`,
    lets a chat start its agent while the person types (`HarnessRequest.prepare`).

    `sign_ins` are the ways it can sign in, the preferred first: a session gets the first secret the machine holds, in
    the variable of its name, and the others empty. A secret of `env` is always needed.
    """
    if isinstance(command, str) or isinstance(tools, str) or isinstance(args, str):
        msg = "harness: `command`, `args` and `tools` are lists of strings, such as ['my-agent', '--fact']"
        raise TypeError(msg)
    return Harness(
        command=tuple(command),
        environment=dict(env or {}),
        arguments=tuple(args),
        model=model,
        provider=provider,
        tools=tuple(tools),
        capabilities=frozenset(capabilities),
        label=label,
        icon=icon,
        sign_ins=tuple(sign_ins),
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
    tool. It signs in with `secret("CLAUDE_CODE_OAUTH_TOKEN")`, a subscription, else `secret("ANTHROPIC_API_KEY")`; an
    `env` setting either variable, or `ANTHROPIC_AUTH_TOKEN` (another endpoint's), signs in with that. It declares `resume`,
    `live_session` (an interactive step's turns reach one `claude` it keeps alive while the step holds its slot) and
    `steer` (a person's instruction reaches the running session through `claude`'s stream-json input) and
    `instructions` (an interactive step's prompt goes into its system prompt, the person's message alone as the prompt).
    """
    sign_ins = (secret(CLAUDE_CODE_TOKEN), secret(CLAUDE_CODE_KEY))
    environment, sign_ins = _signing_in(env, sign_ins, CLAUDE_CODE_GATEWAY_TOKEN)
    return harness(
        command=(FACT_HARNESS, "claude-code"),
        env=environment,
        sign_ins=sign_ins,
        args=args,
        model=model,
        tools=tools,
        capabilities=(RESUME, LIVE_SESSION, STEER, INSTRUCTIONS, PREPARE),
        label="Claude Code",
        icon="claude",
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
    your own: `["-c", 'sandbox_mode="workspace-write"']`). It signs in with a ChatGPT plan's login, the runner home's
    `codex/auth.json`, else `secret("CODEX_API_KEY")`; an `env` setting that variable signs in with it. A session it
    saved resumes in a fresh workspace, so it declares `resume`.
    """
    environment, sign_ins = _signing_in(env, (LoginFile(login_file=CODEX_LOGIN), secret(CODEX_KEY)))
    return harness(
        command=(FACT_HARNESS, "codex"),
        env=environment,
        sign_ins=sign_ins,
        args=args,
        model=model,
        tools=tools,
        capabilities=(RESUME,),
        label="Codex",
        icon="openai",
    )


def pi(
    *,
    provider: str | None = None,
    model: str | None = None,
    tools: Iterable[str] = (),
    args: Iterable[str] = (),
    env: Mapping[str, str | Secret] | None = None,
) -> Harness:
    """
    Return Pi, the harness fact ships as `fact-harness pi`, on `provider`'s `model` (Pi's names: `openrouter`, ...).

    With neither, it runs `openrouter/auto-code` on `openrouter`: OpenRouter's router for coding agents, which picks a
    model for each request within the models and the cost tier set in the OpenRouter account. One without the other is a
    `TypeError`.

    `tools` are the only tools its sessions get, in Pi's names (`read`, `grep`, `find`, `ls`, `edit`, `write`, `bash`);
    empty, Pi's defaults. `env` is added to its own: for a provider in `PI_PROVIDER_KEYS` the key Pi reads, as the
    secret of the same name (`secret("OPENROUTER_API_KEY")`); any other provider's key goes in `env`. It declares
    `resume` and `instructions` (appended to Pi's system prompt; a skill runs as `/skill:<name>`).
    """
    if isinstance(tools, str) or isinstance(args, str):
        msg = "pi: `args` and `tools` are lists of strings, such as ['read', 'grep']"
        raise TypeError(msg)
    if provider is None and model is None:
        provider, model = PI_PROVIDER, PI_MODEL
    if provider is None or model is None:
        missing, given = ("provider", f"model={model!r}") if provider is None else ("model", f"provider={provider!r}")
        msg = f"pi: `{missing}` is missing beside {given}; name both, or neither for {PI_MODEL} on {PI_PROVIDER}"
        raise TypeError(msg)
    key = PI_PROVIDER_KEYS.get(provider)
    return harness(
        command=(FACT_HARNESS, "pi"),
        env={**({key: secret(key)} if key else {}), **(env or {})},
        args=("--provider", provider, *args),
        model=model,
        provider=provider,
        tools=tools,
        capabilities=(RESUME, INSTRUCTIONS),
        label="Pi",
    )
