# Harness adapters

How each harness fact ships drives its agent's CLI: Claude Code, Codex and Pi. They implement the protocol of
[harnesses.md](harnesses.md) and live in the package `harness/`, one folder per harness.

## What they share

The agent's CLI runs as a child in the harness's process group, so killing the harness's tree stops it too. The prompt
goes on stdin, never in the arguments, since Windows limits a command line's length.

Every native line is printed on stdout as it comes, for the raw transcript. An output line over 64 MiB is replaced by a
marker.

No session waits on an approval.

### Windows batch wrappers

An npm install on Windows gives a `.cmd` wrapper, and `cmd.exe` parses a command line again. A harness refuses to start
one with an argument that holds `"&|<>^%!` or a line break, and says to install the native binary.

Refusing is safer than escaping: a mistake in the escaping would be a command injection.

The runner applies the same rule to every command it starts. It also looks a bare command name up on the command's own
`PATH`, because Windows adds only `.exe` to one; its own folder is never searched.

## Claude Code

`claude_code()` runs `fact-harness claude-code`, on sonnet unless the value names a model. It drives `claude -p` with
stream-json output.

### Sign-in and configuration

It signs in with `CLAUDE_CODE_OAUTH_TOKEN` (a subscription), else `ANTHROPIC_API_KEY`: the token when the machine holds
both. A value whose `env` sets either, or `ANTHROPIC_AUTH_TOKEN` for another endpoint, signs in with that alone. In a
container one of the three must be set, else the session ends `credential_error`. The configuration folder is
`.claude-config` under the workspace root, on the run's volume, so a session resumes after the container restarted.

On the runner's own machine, Claude Code uses that machine's configuration. An `ANTHROPIC_API_KEY` in the environment
`fact dev` starts from is used only without the token.

Auto-memory is off, so no notes carry from one run or project to another. `CLAUDE_CODE_ENTRYPOINT` is not passed on: a
worker started from a Claude Code session would label every session with it.

### Permissions and tools

| Case | Permission mode |
| --- | --- |
| the harness value lists `tools` | `dontAsk`, whatever the step asks |
| the step sets a mode | that mode |
| in a container | `bypassPermissions`: the container is the boundary |
| on the runner's own machine | `auto`: a classifier approves or denies each call |

`bypassPermissions` outside a container ends the session `error`.

With `tools`, only the tools named exist, and a call that no rule allows is denied. `Bash(git:*)` gives no general
shell. Any other mode would let a tool outside its rules run.

A call that would prompt is denied and listed in the result.

The self-timers and outside triggers (`ScheduleWakeup`, the `Cron` tools, `RemoteTrigger`, `PushNotification`) are
always off. They wake a session after it answered, and a last part in plain text would hide the answer. Background
commands and subagents stay: the schema tells the agent to answer only once they have finished.

### The answer

`--json-schema` makes the answer a tool call's input. A session can send several `result` messages, because Claude Code
wakes a stopped session when a background task finishes. The answer comes from the last `result` that has one, so a
later part in plain text does not undo it.

The final text is the main session's text between its last other tool call and the answer, else the `result`'s own. A
model may write none, which is why an interactive turn's reply is a field of its answer.

While the answer is written, the part of it that is the `reply` field is sent as text deltas, and nothing of its other
fields.

### Usage

A `result`'s totals are the session's, not the process's: a resumed session continues from the totals its transcript
saved, and a live process adds each turn to them. A step records only what its own process counted, by summing each
`result`'s `model_usage_since_last_result`, cost included.

That field is Claude Code's own per-process figure, so fact estimates nothing here. Subtracting a baseline read from the
session file would depend on an internal format, and a wrong baseline counts twice.

When a `result` lacks the field, a fresh session takes the final totals as its own. A resumed one, or a live turn,
records the tokens of its own messages with no cost, marked partial.

Tokens in include cache writes and reads: most input arrives as cache tokens, so `input_tokens` alone understates it.

Turns are summed over every `result`. Peak context is the largest input of any message of the main session.

A session cut short before any `result` records the tokens of the messages received, partial and with no cost.

### How it ends

- `rate_limited`: the run failed, and an event said the limit refused it or the text reads as a limit. Claude Code may
  go on after such an event, so a successful result is never a limit.
- `no_answer` with the turn limit reached: Claude Code stopped at `--max-turns`.
- `credential_error`: the run failed and its `result` says the API refused the credential (`api_error_status` 401, or
  `api_error` `token_revoked`, which comes as a 403) or that there is no login (`no_credential`). Any other 403, such as
  a model the account may not use, is an `error`.
- `error`: any other error result, a non-zero exit, or no result at all. A `claude` killed by the OOM killer is one.
- `command`: a turn whose message starts with `/<name>` that ran without the model (0 turns, no structured answer:
  `/compact`). Its text is the compaction's notice (`Context compacted · 182K → 2.7K tokens`), else the result's, else
  that it ran.
- `answered` with a structured answer, else `no_answer`.

### Session files

The session is `<config>/projects/<folder name>/<id>.jsonl`, where the folder name comes from the folder `claude` ran
in. Before a resume, a file saved under another folder is copied under the current one, so a planning draft resumes in
the next run's workspace.

### Instructions while it runs

A batch session that takes instructions runs with stream-json input and keeps stdin open. Each instruction is written as
a further user message, which Claude Code gives to the agent once the tool calls in flight finish.

The harness counts it delivered when Claude Code echoes the message or names it in a later line. Stdin closes at the
first `result` with every instruction acknowledged and no turn queued.

An instruction sent but never acknowledged is left undelivered once Claude Code has written nothing for 120 s after a
`result`.

Interactive turns go through a live process instead ([harnesses.md](harnesses.md)).

### Instructions and commands

A request's `instructions` go to `--append-system-prompt-file`, on every turn: a file under
`<root>/.fact-harness/instructions/`, outside every clone, named by a hash of its text. A command line is too short for
them on Windows. The same text gives the same command line, so a live `claude` started with other instructions does not
take the turn (its fingerprint differs) and a new one resumes the session.

An interactive turn (one with instructions) asks `claude` for its commands when it starts the session or when its
message starts with `/<name>`: a short `claude -p --input-format stream-json`, in the agent's folder with the session's
config, gets the control request `initialize` on stdin and answers it before any message, without the model, then exits
once stdin closes (about half a second). The harness reports a `commands` event: every command not built in (the skills
the session loaded, their `descriptionEnding` such as ` (project)` left out), then `/compact`. MCP's commands
(`mcp__...`) and the other built-ins are left out.

A message starting with another built-in, by its name or an alias (`/clear`, `/reset`), ends `command` before `claude`
runs, saying it is not available in a chat; the session goes on as it was.

A message starting with `/<name>` runs as a batch `claude -p` with `--resume`, never through the live process. The
session's live `claude` is stopped first, or it would answer the next turn from before the command; that turn starts a
new one.

Why: a skill and `/compact` were checked by hand in `claude -p` with the message as its prompt. The live process's
stream-json input was not checked with a command, and its turn starts at the echo of its own message, which a command
might not give.

## Codex

`codex()` runs `fact-harness codex`, on Codex's default model unless the value names one. It drives `codex exec --json`,
and `codex exec resume <id>` for a resume. `--skip-git-repo-check` is set because the workspace root, where a session of
several repositories starts, is no git repository.

### Sign-in and configuration

Codex signs in with a ChatGPT plan's login, else `CODEX_API_KEY`. The login is `codex/auth.json` in the runner home, or
`pools/<project>.<pool>/codex/auth.json` for one pool alone (`fact.core.runner_home.login_files`). When one signs the
pool in, the session gets no key. A pool whose own API key was given to the questions of `join` or `configure`, not in
an `--env-file`, is kept from the shared login (`fact.core.runner_home.held_login`; [setting up a
runner](runner-setup.md#joining-and-leaving-a-pool)). A session with neither ends `credential_error` before it starts.

`fact runner join` makes the file ([setting up a runner](runner-setup.md#joining-and-leaving-a-pool)), and Codex alone
refreshes it. The runner names it in `FACT_HARNESS_LOGIN`, and the harness puts a symlink to it in the session's
`CODEX_HOME` (`harness/src/fact/harness/codex/login.py`). Codex writes a refresh through the link, with its lock beside
the real file, so all the machine's sessions share one login. On Windows a symlink needs Developer Mode; without it the
session ends `credential_error`, saying so.

On `docker` the file is in a folder the container mounts ([sandboxes](sandboxes.md#a-harnesss-login)).

A refresh that fails is told apart by Codex's own message (codex-cli 0.180.0):

| What failed | What the harness does |
| --- | --- |
| OpenAI could not be reached, or answered with an error | Runs Codex again after 5, 15, 45, then 120 s, and then ends `error` |
| The refresh token was already used, or the machine signed in to another account since | Runs Codex again once the file has changed, at most three times. After 120 s without a change it ends `error`, never `credential_error`, naming `fact runner configure` |
| The refresh token expired, was revoked, or was refused otherwise (`invalid_grant`) | Ends `credential_error` |

A session that had already worked is resumed with a short message to go on; one that had not starts over. The retries
are in the harness and not in the workflow, because only the harness can tell these failures apart.

`CODEX_HOME` is `.codex-home` under the workspace root, on every pool, the runner's own machine included. No session
reads the Codex login or configuration of that machine's own user (`~/.codex`), or another run's home; the runner home's
login is the one file sessions share. The harness makes the folder first, because Codex refuses a missing one.

### The sandbox mode

Codex takes no list of tools, so a harness value's `tools` choose its sandbox. The first that applies wins:

1. The mode the value's `args` name.
2. The step's `permission_mode`, when it is one of Codex's modes.
3. With `tools`: `workspace-write` when they include `apply_patch`, else `read-only`.
4. `danger-full-access` in a container, `workspace-write` on the runner's own machine.

`danger-full-access` outside a container ends the session `error`, as `bypassPermissions` does for Claude Code.

A chat's `chat-files/`, `attached/` and `fact-api/` are passed as `sandbox_workspace_write.writable_roots`, which
`workspace-write` alone reads: in `read-only` the agent cannot write a file to show.

With `tools`, web search is off unless they include `web_search`. Codex always has its shell, confined by its sandbox.

The mode is passed as `-c sandbox_mode=...`, since `codex exec resume` takes no `--sandbox`. Approvals are always
`never`.

### The answer

The answer comes through `--output-schema`, which Codex sends to the model in strict mode. Strict mode takes only
objects that require every property and allow no others, so fact's schema cannot go as it is.

The harness rewrites it: every property is required, and the optional ones accept null. It drops those nulls from the
answer, and the runner then validates the answer against the step's own schema.

The last agent message is the answer, so the final text is the message before it, when there is one.

### Events

Each Codex item becomes one tool call and, once completed, one result: a command is `shell`, a file change
`apply_patch`, an MCP call `<server>.<tool>`, a web search `web_search`, a collaboration tool `collab.<tool>`. Its plan
is a line of the step's log. A command Codex declined is a denied tool.

Every item type of codex-cli 0.180.0 is translated or knowingly passed over
(`harness/src/fact/harness/codex/stream.py`); one added later gives the `unknown` notice. For these Codex sends little
more than a name:

| Item | Becomes | Work the agent did |
| --- | --- | --- |
| `tool_call` of `exec` | Nothing: it wraps commands, file changes and other calls that are items of their own | Yes |
| `tool_call` of another tool (`sleep`, `view_image`, ...) | A call named after the tool, its input and result empty. It may come only once completed | Yes |
| `sub_agent_activity` `interacted`, `interrupted` | A call `collab.interacted` or `collab.interrupted`, empty too: Codex sends it in place of the call that messaged or interrupted a subagent | Yes |
| `sub_agent_activity` `completed` | A log line: Codex does not say which subagent finished, so there is no task to name in a notice | Yes |
| `function_call_output`, `hook_prompt` | A log line: they are given to the session, and Codex leaves out their text | No |

Work the agent did decides what another try does after a login that could not be refreshed: it resumes the session, or
starts over when there was none.

An error gives a log line and a notice. One Codex retries itself is a warning, and a usage or rate limit says so. Codex
sends no text deltas.

### Usage

Tokens come from the last completed turn. Its events give only totals, so turns (model calls) and peak context come from
the `token_count` records of the session file. A count repeated unchanged is no new call.

A resume appends to the session's file, and its totals are the whole thread's. The harness reads what the file held
before it starts, counts only what comes after, and subtracts the earlier totals, so each step records its own usage.

A session cut short records the tokens its file counted, marked partial.

#### Codex's cost

Codex reports tokens and no cost, so fact estimates it from OpenAI's Standard API prices, a table kept by hand
(`harness/src/fact/harness/codex/prices.py`). Why: [a cost no harness reports is
estimated](../adr/2026-12-27-a-cost-no-harness-reports-is-estimated-from-a-price-table.md).

Each `token_count` record is one model call, priced by its own counts (`last_token_usage`) on the model of the turn it
is in (`turn_context`). Codex's input tokens include the cached ones and the cache writes, so what is left of them is
priced as uncached input. A call over the model's long context limit is priced at the long rates throughout, which is
why the calls are priced one by one and not from the totals.

A resume prices only the records after the earlier ones, and a session cut short the calls it recorded. The cost is
unknown without a session file, or once one call ran on a model that is not in the table. Nothing marks it as estimated,
in the result, the database or the UI.

Codex has no turn limit, so `max_turns` is not applied.

### Usage windows

A session signed in with the subscription (an `auth.json` in its home) reports the plan's usage windows for the [usage
watch](runner-pools.md#usage-watch) (`harness/src/fact/harness/codex/usage_windows.py`). One signed in with
`CODEX_API_KEY` alone reports none.

They come from the `rate_limits` of the session file's `token_count` records, since the `--json` events carry none (seen
with codex-cli 0.180.0). On a resume, only the records after the earlier ones count.

A window is known by its length, never by its place: a plan with weekly windows alone gives the weekly one first. The
result gives each its length in minutes, and the id of its limit when Codex keeps that apart from the plan's, such as
one model's (`usage_windows.codex`, `core/src/fact/core/codex_usage.py`).

### How it ends

- `answered`: a turn completed and its answer parses as JSON.
- `credential_error`: what stopped it reads as a refused or missing key (`401 Unauthorized`, `invalid_api_key`, not
  logged in), or as a login a person must make again.
- `rate_limited`: it reads as a usage limit, an exhausted quota or a 429. The reset is the one of the used up usage
  windows, else unknown: the error gives it only as a sentence in local time.
- `no_answer`: a turn completed with no usable answer.
- `error`: anything else, a missing `codex` included.

An error that Codex recovered from stops nothing: a completed turn clears it.

### Session files

The session is one file, `sessions/<yyyy>/<mm>/<dd>/rollout-<time>-<id>.jsonl` in the Codex home. Codex finds it by its
id, so that file alone, put back at its path in a fresh workspace, resumes the session with its context.

The version comes from `codex --version`, and the model from the session file's last `turn_context`.

### Instructions and commands

Codex declares no `instructions` and reports no commands: its interactive step gets the prompt and the message as one
prompt. Its app server has a `skills/list` request, but the harness drives `codex exec`, and Codex was not installed
where this was built, so nothing of it was tried.

## Pi

`pi()` runs `fact-harness pi` on OpenRouter's router for coding agents, `openrouter/auto-code`; `pi(provider=, model=)`
names another. One without the other is a `TypeError`: `--provider` needs a model, and a step should say what it runs.
It drives `pi --mode json`.

The value names its provider (`Harness.provider`), which the step records. `--provider openrouter --model
openrouter/auto-code` finds the router: Pi 1.11 lists it under that whole id, and tries the whole id before a fuzzy
match on `auto-code`.

### Sign-in and permissions

Pi reads its provider's key from that provider's own variable. `pi()` references it as the secret of the same name for
the providers it knows (`OPENROUTER_API_KEY` for `openrouter`). Any other provider's key goes in `env`.

Pi has no permission checks, so `permission_mode` and `isolation` change nothing. A project that uses Pi on a `local`
pool gives it the runner's machine.

`--approve` is set when Pi runs in a clone: without it, Pi skips the repository's skills outside its interactive mode.

### Instructions and commands

Pi declares `instructions`: they are appended to its system prompt with `--append-system-prompt <file>` (the same file
as Claude Code's, which Pi reads because the path exists).

An interactive turn that starts the session or whose message starts with `/` asks `pi --mode rpc -ne --no-session` (with
`--approve` in a clone) for `get_commands`, which Pi answers without a model. The harness reports its skills by their
bare names and its prompt templates; a message starting with `/<skill>` is sent to Pi as `/skill:<skill>`, Pi's own name
for it, which Pi expands in json mode too. Pi's own commands, `/compact` among them, work only in its terminal and are
not listed: such a message goes to the model as text.

Both were checked on Pi 1.10 in this sandbox, without a model: `get_commands` lists a project skill under
`.agents/skills/`, and the source shows `/skill:` expanded for every prompt and `--append-system-prompt` reading a file.

### The answer

Pi has no answer schema, so the harness adds one as a tool. Every extension is off but fact's own, which registers
`submit_answer` with the step's schema as its parameters. Pi checks the arguments, so a wrong answer goes back to the
model, and the call ends the session.

With `tools`, Pi gets those and `submit_answer`. Without, it keeps its default tools.

A session that ends with neither an answer nor an error gets one corrective turn: a second Pi process resumes it with a
prompt asking for the answer. After that it ends `no_answer`. A second process is simpler to test than a hook in the
extension, and Pi exits once its prompts are done.

### The turn limit

Pi has no turn limit of its own. The harness counts its turns and stops it at `max_turns` without an answer:
`no_answer`, with the turn limit reached and no corrective turn.

### Usage

Each step sums every model call of its own processes: tokens in include cache reads and writes, and the cost is what Pi
reports. Peak context is the largest input of one call.

The same calls are also summed per model that answered (`fact.harness.pi.served_models`). A message's `model` is the one
asked for, and its `responseModel` the one that answered, set only when the two differ. A call that failed or was
stopped before any answer counts for no model, since its message names only the one asked for, which may be a router.

### How it ends

Pi exits 0 after an error it reports in its last message, and non-zero for a key it cannot find. The text of either
decides the end: `credential_error` for a missing or refused key, `rate_limited` for a limit, a quota or missing
credits, else `error`.

A limit's reset is read from the text when it gives one: a timestamp, or a wait such as `try again in 2h 30m`.

### Session files

Each session has its own folder, `<root>/.pi-sessions/<id>/`, with Pi's session file and fact's extension. The result
names both. The harness chooses the session's id, so the folder and the extension exist before Pi starts.

Pi resumes a session in the folder its header names, and exits when that folder is gone. The harness first rewrites the
header to the folder Pi now runs in.
