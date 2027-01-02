# Harnesses

A harness is a program that runs one agent session in the run's sandbox by the harness protocol. This page covers how a
project names one, the protocol, how a session ends, and where its secrets come from.

## Harnesses

fact knows the protocol, never a harness. Claude Code, Codex and Pi are implementations fact ships, and a project can
bring its own, a peer of those, with no change to fact.

Nothing outside a harness's own code branches on which harness it is.

Why: [Harnesses are programs in the sandbox](../adr/2026-12-03-harnesses-are-programs-in-the-sandbox.md).

### Configured per step, in project code

In `fact.sdk` a harness is a plain value: the command to run, its environment, arguments, model, tools and declared
capabilities.

`claude_code(...)`, `codex(...)` and `pi(...)` return one for the harnesses fact ships, and `harness(command=[...],
capabilities={...}, env={...})` makes a custom one.

A workflow class sets its default, and every agent step may set its own. Values are Python, so a project keeps reusable
ones in a module beside its workflows.

One run can use several harnesses and model providers, one per step:

```python
from fact.sdk import Agent, Workflow, claude_code, harness, pi, secret

opus = claude_code(model="opus")
glm = claude_code(
    model="glm-4.6",
    env={
        "ANTHROPIC_BASE_URL": "https://open.bigmodel.cn/api/anthropic",
        "ANTHROPIC_AUTH_TOKEN": secret("ZAI_API_KEY"),
    },
)
kimi = pi(provider="openrouter", model="moonshotai/kimi-k2", env={"OPENROUTER_API_KEY": secret("OPENROUTER_API_KEY")})
mine = harness(command=["my-agent", "--fact"], capabilities={"resume"})


class Standard(Workflow):
    harness = opus
    implement = Agent("Implement", harness=glm)
    review = Agent("Review", harness=kimi)
```

Code is the one place. No YAML file of a project names a harness or a model, and a planner writes no override for a
task.

Pointing Claude Code at another endpoint is only its environment (`ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN`,
`ANTHROPIC_DEFAULT_*_MODEL`), so fact has no model of providers or accounts.

`pi()` runs on OpenRouter's router for coding agents, `openrouter/auto-code`, unless the code names a provider and a
model. The router picks a model for each request, within the models and the cost tier set in the OpenRouter account. Why
the default: Pi reaches any model, and a fixed one would be out of date within weeks. A comparison names a fixed model,
since two runs on the router may not use the same ones.

A harness value may name its provider, which a step records beside its model. What a step ran on is each model that
answered, never the router's name, with the calls, tokens and cost of each. Its main model is the one that answered the
most calls.

What a harness reports for cost is what is recorded, right or wrong, and fact never corrects it.

Codex reports tokens and no price, so fact estimates its cost from a table of OpenAI's standard API prices in fact's
code, by the model served: input, cached input, cache writes and output each at their own rate. Each model call is
priced on its own, since a call over the model's long context limit costs more. A model the table does not have keeps an
unknown cost. Why: [A cost no harness reports is
estimated](../adr/2026-12-27-a-cost-no-harness-reports-is-estimated-from-a-price-table.md).

### Chosen during a run

A step's call may name its harness, over the one the step declares: `await self.implement(harness=glm)`. Workflow code
can so pick one from anything it knows: the run's [experiment](experiments.md#read-by-workflow-code), the task's
complexity, an earlier step's answer.

It holds for every session that call starts: the step's own, and the fix sessions of a step that loops, such as `Checks`
and `ChangeSet`. Every step type that runs agent sessions takes it, but `Interactive`, whose
[choices](#a-person-picks-among-the-choices-a-chat-offers) are the person's. The next call starts from the declared one
again.

### Chosen from what the machine has

`harness=` also takes a chooser, an async function of the run that returns a harness. The step calls it before each
session it starts, after the [pool's hold](runner-pools.md#what-a-pause-holds) is checked, once the run's workspace is
on the machine that runs the session.

In it, `await run.has_secret("CODEX_API_KEY")` asks that machine whether it holds the secret: the pool's env file, the
runner's `.env`, its environment, in the order a harness's secrets are filled. The answer is yes or no, never the value.
The chooser may also read the task, its complexity and labels.

Why the step calls it and not the workflow before the call: a run may change machine at the hold before a session, after
a [pool's pause](runner-pools.md#the-pool-is-chosen-at-every-grant), so an answer read earlier could be about another
machine.

`has_secret` is an activity on the workspace's machine, so its answer is in the run's history and the workflow stays
deterministic. It is refused while the run holds no workspace.

`await run.can_use_harness(codex())` asks the same machine whether a harness can run there: its CLI installed (on `PATH`
on `local`, in the run's image on `docker`) and one of its sign-ins present, and not [paused for its
usage](runner-pools.md#a-usage-limit-pauses-a-harness-not-the-pool) in the run's pool. Each harness value declares its
own sign-ins, so it holds for Claude Code, Codex, Pi or a custom harness alike. A project's own chooser so falls back
with no change.

**The first a machine can use.** The SDK ships the usual chooser: a list of harnesses in order, of which each session
takes the first its machine can use. When all it can sign in to are paused, it takes the first of those, and [the run
holds](runner-pools.md#a-paused-harness-and-the-run). A workflow that should run on several accounts, or go on with one
when the other's usage runs out, names it: Opus, else Astra. Because it is a list and not a function, fact can read it,
so the run goes only to [a pool that has one of them](runner-pools.md#a-run-goes-to-a-pool-that-has-its-harnesses).

The secret names `has_secret` tests are the project's choice, harnesses' or any other. fact never predicts which secrets
a machine should hold.

### A person picks among the choices a chat offers

An interactive step may offer several harnesses by name, and the person picks one in the
[composer](ui-chats.md#the-composer):

```python
chat = Interactive(
    "Chat",
    prompt="chat",
    output=Proposal,
    choices={
        "Opus": opus,
        "Sonnet": sonnet,
        "Astra": codex(model="gpt-6.3-astra"),
        "Sol": codex(model="gpt-6.2-sol"),
    },
)
```

The default, which a new chat starts on, is the first one that a pool of the project has. So a chat starts on Opus, or
on Astra in a project with Codex alone. A chat goes to a pool that has its pick's harness, whatever the default. A step
without `choices` runs on its harness, and its chat shows no picker.

Why the code lists them, and not the harness: each choice carries its own endpoint, credentials and tools, so any
provider works, and code stays the one place a harness or a model is named. The person only picks among what it offers.

- **The pick belongs to the chat.** It is kept with the session, so it survives a pause and a resumed draft. A new chat
  starts on the default again: one expensive choice must not quietly become the norm.
- **The model changes on any message, the harness never does.** A choice on the same harness as the session applies from
  the next turn. One on another harness is for a new chat only, because a harness cannot resume another's session.
- **A choice no pool of the project can run is shown disabled**, naming what is missing. One that a single pool can run
  is offered, whatever the others lack. No choice's secret is [required](#required-inputs) for the project's version to
  load.

A harness value says how it is shown: its label ("Claude Code") and its icon, which the harnesses fact ships set. A
harness with no icon of its own gets a generic one. Nothing in the UI branches on which harness it is.

### Tools are the harness's own

Tool names and rules are the harness's: Claude Code's `Read` and `Bash(git:*)`, Pi's `read`, `grep` and `edit`. Each
harness fact ships has defaults, and the project sets its own in the value.

fact's guarantees never rely on them. The path limit, the push, and what fact reads from GitHub are enforced outside the
session: [security](security.md).

### It runs in the sandbox

The whole harness, its adapter included, runs in the run's sandbox.

No harness code runs in the runner process, which holds the pool tokens and the GitHub and Temporal tokens it gets from
the API, and serves several projects. In the sandbox a harness holds nothing the agent does not already have.

The runner keeps only the mechanics, the same for every harness: start the command, heartbeat, kill its process tree on
cancel, store the transcripts, save and restore the session's files, and validate the result.

The step's harness value travels as data, with the names of its secrets and never their values.

### Harnesses fact ships

They ship as `fact-harness`, a small package of fact's own version. A run always uses the adapter that matches its SDK.

An image that uses a harness fact ships has `uv` and that harness's CLI. fact's stock images carry `uv` and the
harnesses fact ships. A project's own image carries what its own harnesses need, and a custom harness needs nothing of
fact's.

OpenCode is left out for now: it is being rewritten, and its prompts may block a headless run.

A session reads no configuration of the machine's own user: its config folder is on the run's volume, `~/.claude` is
never mounted, and Claude Code's memory between sessions is off, so no notes carry between runs or projects.

Nothing waits on an approval prompt.

An agent's permission checks are off only in a container, which is the boundary there. On a `local` runner they stay on.

A step that lists its tools gets only those, whatever its permission mode, so a command no rule allows is denied even in
a container. Codex takes no such list, so its harness picks Codex's own sandbox mode from the tools instead.

Tools that wake a session later (timers, schedules, outside triggers) are refused, since they would wake it after its
answer. Background commands and subagents stay allowed, and the agent answers only once they have finished.

## The protocol

The protocol is part of the SDK's API snapshot. Its model is `core/src/fact/core/harness_protocol.py`.

### Request

The request is a JSON file named by `FACT_HARNESS_REQUEST`: the prompt, the answer's JSON Schema, the model, the tools,
the arguments, the turn limit, the session to resume, the working directory and the instructions, the last three
optional.

### Instructions

An interactive step gives its prompt, the rules the agent works by, as the request's *instructions*. The harness puts
them in its agent's system prompt, on every turn. The request's prompt is then the person's message exactly as they
wrote it.

Why: an agent runs a command only when the message starts with it, so a first message wrapped in fact's prompt could not
start a chat with a skill. In the system prompt the rules also outlive a compaction.

A harness declares `instructions` when it supports them. One that does not gets the step's prompt and the person's
message as a single prompt. Every other agent step keeps its single prompt.

### Where a session starts

The harness command runs in the workspace root and keeps its session files there, outside every clone, so a checkpoint
never commits them.

It starts the agent's CLI in the request's working directory, a folder relative to the root.

That folder is the clone when the workspace holds exactly one repository, so the CLI loads the repository's own setup as
a developer's session does: `AGENTS.md`, `.claude/settings.json`, skills and subagents.

It is unset for several repositories, which start at the root.

The harness stays at the root and only the agent moves, because fact's own runs take the harness from the branch's
clone, which may be older than the worker. An older harness ignores the field and starts the agent at the root, where
its session files are still outside the clone.

A session resumes from the new folder even when it started at the root.

### Events

The harness appends fact's transcript events to the JSON-lines file named by `FACT_HARNESS_EVENTS`.

| Event | Says |
| --- | --- |
| `message` | A complete message |
| `text_delta` | The agent's text as it is written, which its complete `message` replaces. In an interactive turn, the reply as it is written, ended by the tool call that gives the answer. Optional |
| `tool_call`, `tool_result` | A tool's use and its result |
| `usage`, `session`, `progress` | The tokens so far, the session, and what the agent is doing |
| `notice` | Something that happened to the session rather than in its conversation |
| `commands` | The commands a person can start a message with, each with its name, description and argument hint. Optional |

A notice has a `notice_type` (`compaction`, `rate_limit`, `api_retry`, `background_task` or `unknown`), a severity
(`info`, `warning`, `error`) and its text. A refused rate limit or a failed request is an `error`.

A `background_task` notice also carries its task as `background_task`: `task_id`, `task_type` (`command`, `agent`,
`monitor` or `other`), `task_status` (`started`, `completed`, `failed` or `stopped`), `description` and `tool_call_id`,
the call that started it. A harness sends one when the work starts and one when it ends; work the agent waits for sends
none.

The UI reads these fields and never the text, which is for people, so rewording it changes nothing the UI shows.

A native line that a harness neither translates nor drops as noise becomes an `unknown` notice naming its native type,
and a warning in its log. What the transcript does not cover yet therefore shows, and coverage grows from it.

A subagent's events name the tool call they run under (`parent_id`), and the UI nests them there. `session` names the
workspace root it runs in (`cwd`), so the files edited can be matched with the files changed. Both are optional: a
harness without such a notion leaves them out.

The UI renders only these events. The harness's native output is kept beside them as a raw transcript, for debugging.

### Commands

In an interactive session a person can start a message with `/<name>`, as in the agent's own terminal. The repository's
skills are the commands that matter: the workflows a team already uses work in fact unchanged.

fact never looks for skills itself. The harness asks its agent what it has and reports it in the `commands` event, since
each agent reads its own folders. Claude Code answers this before any message and without calling the model.

The harness reports the skills the session loaded and, of its agent's own commands, only `/compact`. It also turns
`/<name>` into whatever its agent expects.

Why not the others: they act on a terminal fact does not show, or on what fact decides, such as the model or which
session goes on. A person who types one is told that it is not available in a chat.

A name the agent does not know is an ordinary message. A harness that reports no commands still passes every message on.

Only the skills the session can load count. A skill is committed in the repository; a plugin the repository enables is
not installed.

### Result

The result is a JSON file named by `FACT_HARNESS_RESULT`: how the session ended, the structured answer, the final
message, the session id, the paths of the files that hold the session, and usage.

Usage is tokens in and out with cache reads and writes, cost when the harness reports it, turns and peak context. After
a usage limit the result gives the reset when known.

A step records only what its own process consumed, never a resumed session's running total.

### Steering

A harness that declares `steer` gets `FACT_HARNESS_STEERING` for every session but an interactive turn: a JSON-lines
file of a person's instructions that the runner appends to while the session runs.

The harness gives each new instruction to the running session at the earliest point its agent allows, never cutting a
tool call short.

It then writes a user `message` event carrying the instruction's id. That event is the runner's proof of delivery.

For a harness that does not declare it, such as Codex and Pi, an instruction waits for the next session.

## How a session ended

The end is a field of the result, from a fixed set, never guessed from text by the host. A custom harness is treated
exactly as fact's own.

| End | Counts as |
| --- | --- |
| `answered` | Judged by its structured answer |
| `command` | In an interactive turn, the agent ran a command of its own, such as `/compact`, and the model gave no answer. Not a failure: the result's text is shown as a notice |
| `no_answer` | The step fails |
| `credential_error` | A [runner configuration error](runner-pools.md#a-runner-configuration-error-pauses-its-pool): the pool is paused until a person resumes it, the run waits, no failure |
| `rate_limited` | Its harness is paused; the step goes on with another, or is resumed after the reset ([runner pools](runner-pools.md#a-refused-session-goes-on-elsewhere-or-waits)) |
| `interrupted` | Resumed on the next attempt, as when a worker stops |
| `error` | `failed_error` |

A session is resumed at most once, when fact's worker stopped or died during it, or when the agent answered `blocked`
with `retryable: true`.

A step that ended `failed_error` is tried once more, counted apart, its session resumed when it has one.

A session stopped at its step's time or turn limit is resumed by the step while it makes progress, a bounded number of
times ([a limit pauses an agent session](observability.md#a-limit-pauses-an-agent-session)). The harness stops its agent
on the worker's signal and writes its result, as for a worker shutting down.

A harness whose agent has no turn limit of its own may stop it at the step's. Codex offers no way to, so a step's turn
limit does not apply to it.

## The structured answer is required

Every harness returns the answer that matches the step's schema: natively where its CLI can, otherwise through the
harness itself, such as a submit tool whose parameters are the schema.

The host validates the answer against the schema again.

The step's outcome comes from that answer, not from the command's exit code.

## Sessions are files the harness names

The result names the session id and the paths that hold it. fact saves those files to the artifact store and puts them
back at the same paths before a resume, passing the id in the request.

Waits on a person and interactive turns therefore work on any harness that can resume.

A session resumes only on the harness that started it. A run is pinned to its workflow version, so that harness is still
in its code.

## Capabilities

A harness value declares its capabilities, such as `resume`, `steer` and `instructions`. The project check and the
worker's loader verify them.

A step that needs a resume (an interactive step, a question's answer, a retried `blocked` session) refuses a harness
without it.

## Secrets come from the pool's environment

A harness value's environment references secrets by name, `secret("OPENROUTER_API_KEY")`. The runner fills them when it
starts that command, from the environment its pool supplies.

| Where | The environment |
| --- | --- |
| Your own machine (`docker`, `local`) | The runner's `.env` and the pool's env file |
| GitHub runners | The project's Actions secrets, masked in the public log |
| A later pool | The provider's own mechanism |

fact stores no secret and offers no secret store. Every pool already has a way to hold secrets, so a store in fact would
only add liability.

Why: [Secrets come from the runner, fact stores
none](../adr/2026-12-03-secrets-come-from-the-runner-fact-stores-none.md).

A value never goes in the repository or a Temporal payload. It is given only to the command whose step references it,
and is scrubbed from transcripts and logs.

### A subscription or an API key

Claude Code and Codex each sign in with a subscription or with an API key, both supported the same way:

| Harness | Subscription | API key |
| --- | --- | --- |
| `claude_code()` | `CLAUDE_CODE_OAUTH_TOKEN`, made once with `claude setup-token` | `ANTHROPIC_API_KEY` |
| `codex()` | A ChatGPT plan's login | `CODEX_API_KEY` |

When the machine holds both, the subscription signs the session in, and `claude_code()` never falls back to the key by
itself. Why: a key bills real money, so spending it is the project's choice.

A workflow makes that choice by listing both, the second naming its key:

```python
subscription = claude_code(model="opus")
api = claude_code(model="opus", env={"ANTHROPIC_API_KEY": secret("ANTHROPIC_API_KEY")})


class Standard(Workflow):
    harness = first_usable([subscription, api])
```

Its sessions run on the subscription until its reserve, then on the key until the project's [daily
budget](runner-pools.md#budgets) is spent, then wait for the first of the two to come back.

A subscription is watched against its usage windows ([the usage reserve](runner-pools.md#the-usage-reserve)); an API key
is billed per call and is not watched.

A Codex subscription is a login file, `auth.json`, that Codex refreshes, not a variable
([research](../research/2026-12-codex-subscription-auth.md)). `fact runner join` makes it with `codex login
--device-auth` into the runner home, one per machine as Claude Code's token is, or one for a pool alone as the env files
allow. `join` says that the account must allow device code login, in ChatGPT's security settings.

Every session's Codex folder links to that one file, never a copy: a symlink on `local`, a bind mount of the folder that
holds it and its lock on `docker`. Codex's own lock beside the file and its compare-and-swap coordinate the refreshes,
and fact refreshes nothing itself.

Why one file and not copies: a refresh rotates the refresh token, so every other copy would fail at its next refresh.

### A credential that fails

| What failed | What fact does |
| --- | --- |
| A refresh that could not reach the provider, or that the provider answered with a server error | The session's start is retried, with a backoff, as any activity |
| A refresh refused as reused (`refresh_token_reused`), the race of two sessions refreshing at once | The session is retried once the login file has changed, the winner's refresh in it. Never a configuration error |
| A login a person must make again: Codex's refresh token expired, invalidated or refused (`invalid_grant`), a Claude Code token expired after its year or revoked, an API key refused | A [runner configuration error](runner-pools.md#a-runner-configuration-error-pauses-its-pool), naming the harness and the command that signs in again, `fact runner configure` |

Claude Code's token from `claude setup-token` lasts a year and is never refreshed, so its end is the last row too.

### Still open

- How long a Codex login stays usable on a runner nobody uses: the refresh token's lifetime is not in Codex's source. If
  it ends, the next session raises a runner configuration error and a person signs in again. Whether the runner should
  keep it alive while idle waits for that number.
- Codex through its app-server, where the runner alone refreshes and sessions get only the tokens: revisited only if the
  shared file fails in practice.

## Required inputs

Each harness value declares what it needs before any session can start: its CLI, on `PATH` on `local` or in the image on
`docker`, and every secret it references.

On `local`, Claude Code's credential is the person's own login.

For an interactive step with [choices](#a-person-picks-among-the-choices-a-chat-offers), only the default's are
required.

**A missing secret never refuses a runner.** A worker loading a project version does not check the secrets its harnesses
reference, so a runner serves a project whatever secrets it holds. A step that needs a secret the machine lacks fails,
naming the secret.

Why: which secrets a machine should hold is the project admin's decision, and they reach well beyond harnesses. fact
cannot predict which a run will need, since the workflow's code chooses its harness at each call from what the machine
has.

**When a session starts**, the runner fills its secrets and the harness signs in. A secret the machine lacks, or a
credential the provider refuses, is a [runner configuration
error](runner-pools.md#a-runner-configuration-error-pauses-its-pool): the project's to fix on that pool, never an agent
outcome, never a factory error.

## Not part of the protocol

Usage windows stay Claude Code's and the runner's: [runner pools](runner-pools.md).
