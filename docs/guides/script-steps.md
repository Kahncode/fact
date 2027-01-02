# Script steps

How to write a `Script` step: a command of your project's repository that a fact workflow runs as a step. For project
authors. How fact's own steps fit together is in [The workflow SDK](../spec/workflow-sdk.md).

The script imports no fact library, so it can be in any language. It talks to fact through files named by environment
variables, its output and its exit code.

## Declaring the step

```python
class Standard(Workflow):
    deploy = Script(
        "Deploy preview",
        run=["uv", "run", ".fact/steps/deploy.py"],
        input=DeployIn,
        output=DeployOut,
        max_duration="40m",
    )

    async def steps(self) -> None:
        result = await self.deploy(DeployIn(env="dev"))  # a DeployOut
```

| Option | Meaning |
| --- | --- |
| `run` | The command, a list of arguments (no shell) |
| `description` | What the step does, in one sentence: the run graph and the step's panel show it |
| `folded` | True: the step is in no view, and its warnings show on the step it follows |
| `hidden_until_started` | True: the step shows only once it ran, off the graph's main path |
| `input`, `output` | Optional Pydantic models of what goes in and what comes out |
| `max_duration` | The step's limit: a `timedelta`, or a number with `s`, `m`, `h` or `d`, such as `"90s"` or `"2h"` |
| `workspace=False` | Run without a checkout, in the step's own folder |
| `writes=False` | The script changes nothing in the clone: a branch head it moved is a warning on the step |
| `external=True` | The script has an effect outside its sandbox (a deploy, a message). It must then set `dry` |
| `dry` | What an external step does in a dry run (below) |
| `env` | Variables the command alone gets: strings, and secrets by name ([Secrets](#secrets)) |

## Where it runs

The command runs where the run's other commands run (on a `docker` pool, in the run's container), never in a factory
process. It gets that environment, what the step's `env` adds, and nothing more.

Its working directory is the home repository's clone, so `run` names files of the repository.

A script that writes ends with a checkpoint whatever its outcome: what it committed is pushed, and what it left
uncommitted is committed first as `wip:`. With `workspace=False` nothing is pushed.

## Secrets

A script that reads a provider's API names the secrets it needs, as a harness does:

```python
check = Script(
    "Read usage",
    run=["uv", "run", ".fact/steps/usage.py"],
    output=Findings,
    workspace=False,
    env={"USAGE_TOKEN": secret("USAGE_TOKEN"), "REGION": "eu"},
)
```

The key is the variable the script reads, and `secret("...")` the name the runner holds it under. A value is a string or
a `secret(...)`; `fact.sdk.check` refuses any other, and the protocol's own variables. Never write a secret as a string:
a string is stored and shown as it is.

The runner fills each secret when it starts the command, from the same places as a harness's, the first that has it:

1. the pool's env file, `pools/<project>.<pool>.env` in the runner's folder;
2. the runner's `.env`;
3. the runner's own environment. On a `local` pool every command inherits that one, agents included, so keep a script's
   secret in a file.

On GitHub runners they come from the repository's Actions secrets.

Only that command gets the value. The workflow, the step's inputs and every other step see the name alone, and the value
is scrubbed from the step's log, result and events (one under 8 characters is not, as it would mangle ordinary text).

**A script never writes a secret to a file in the workspace**, its result and events included: an agent of the same run
could read it there, where nothing is scrubbed.

When the machine lacks a secret, the command does not start. The run's pool is paused, naming the secret and the step,
and the run waits: it goes on in another pool that can take it, or in this one once a person has set the secret and
resumed the pool. `fact runner status` lists the secrets the project's scripts name and the machine lacks.

A `ChangeSet`'s `classifier` is the exception: it is optional, so without its secret it is skipped, the pool is not
paused, and the PR says why there is no answer ([change sets](../as-built/change-sets.md#the-classifier)).

## Step protocol

Each attempt gets a folder of its own, `<workspace>/.fact-steps/<stage>-<attempt>/`. It is outside every clone, so
nothing in it is ever committed.

| Variable | The file it names |
| --- | --- |
| `FACT_INPUT` | `input.json`: the step's input, as JSON |
| `FACT_CONTEXT` | `context.json`: the run context, as JSON |
| `FACT_RESULT` | `result.json`: where the script writes its result, as JSON |
| `FACT_EVENTS` | `events.jsonl`: where the script appends events, one JSON object per line |

The protocol is part of fact's version: a change to it moves the version, as a change to the SDK does.

### Input

A step's input holds only its own parameters. The run page shows it in the step's Inputs tab, with the command.

### Run context

The framework writes the run context for every `Script` step, one without input too. The workflow passes nothing for it.

`dry` is true only for an external step with `dry="self"` in a dry run.

```json
{
  "run_id": "...",
  "stage_id": "deploy",
  "attempt": 1,
  "project": "acme",
  "task": {"key": "gh:acme/app#12", "title": "...", "labels": [], "body": "...", "acceptance_criteria": []},
  "dry": false
}
```

### Result

A step that declares an `output` must write its result. It fails when the script exits 0 without one, when the result is
not JSON, or when it does not match the `output` model; the step shows the reason.

### Events

Each line is an object with one key:

```json
{"output": {"output_type": "deployment", "url": "https://..."}}
{"notify": {"title": "...", "body": "...", "link": "https://...", "severity": "warning", "icon": "time"}}
{"progress": "uploading"}
{"usage": {"model": "acme/judge-1.3", "tokens_in": 1200, "tokens_out": 40, "cache_read_tokens": 200, "cache_write_tokens": 0, "cost_usd": 0.0004}}
```

- `output` records an output of the run. Its `key` defaults to its `output_type`.
- `notify` sends a notification to a person, as `self.notify` does: only `title` is required. `severity` is `info` (the
  default), `warning` or `error`; `icon` a name of the list in `fact.core.notices`; `chat` a `label` and a `message`,
  for a button that starts a planning chat.
- `progress` is a line of the step's log. The last one becomes a passed step's summary.
- `usage` says what one call of a model used ([below](#the-models-a-script-calls)).

The file is read once the script has exited. Its outputs, notifications and usage are kept whatever the outcome. A line
that is none of these fails a step that would have passed.

### The models a script calls

fact does not see the calls a script makes, so a script that calls a model appends one `usage` event per call. They
count in the run's cost, Insights and the project's daily budget, as an agent's do.

| Field | Meaning |
| --- | --- |
| `model` | Required. The model that answered, up to 100 characters |
| `tokens_in` | Required. Every prompt token, those read from or written to a cache included |
| `tokens_out`, `cache_read_tokens`, `cache_write_tokens` | 0 when left out |
| `cost_usd` | What the call cost, in US dollars. Leave it out when you do not know it, never write 0 |

No number is negative, and any other field is an error.

fact adds the calls up on the step, whether it passed, failed, timed out or was stopped. The step shows the model of the
most calls. One call without a cost makes the step's cost unknown, and the run counts it as such.

Write the event as soon as the reply is read, before checking its content: a call whose answer you cannot use is billed
too.

```python
reply = call_the_model(prompt)
used = {"model": reply["model"], "tokens_in": reply["usage"]["input_tokens"], "cost_usd": reply["usage"]["cost"]}
with Path(os.environ["FACT_EVENTS"]).open("a", encoding="utf-8") as events:
    events.write(json.dumps({"usage": used}) + "\n")
```

### Output and exit code

stdout and stderr are the step's log.

| Exit code | Outcome |
| --- | --- |
| `0` | `passed` |
| `2` | `needs_human`: the run ends and waits for a person |
| Any other, or a timeout | `failed_error`: the run ends `failed` |

A failure's summary ends with the last lines of its output, so print the reason last.

## Dry runs

A dry run replays a workflow without reaching outside its sandbox. A script that is not external runs in it as usual.
`fact.sdk.check` requires an external one to say how it behaves:

- `dry="self"`: the script runs with `"dry": true` in its run context, and must reach nothing outside;
- `dry=<output>`: the script is skipped, and the step returns that output (the `output` model, or its data).

## A whole script

```python
import json
import os
from pathlib import Path

given = json.loads(Path(os.environ["FACT_INPUT"]).read_text(encoding="utf-8"))
context = json.loads(Path(os.environ["FACT_CONTEXT"]).read_text(encoding="utf-8"))
url = f"https://{context['run_id']}.{given['env']}.example.com"
with Path(os.environ["FACT_EVENTS"]).open("a", encoding="utf-8") as events:
    events.write(json.dumps({"output": {"output_type": "deployment", "url": url}}) + "\n")
Path(os.environ["FACT_RESULT"]).write_text(json.dumps({"url": url}), encoding="utf-8")
```
