# fact-worker

The Temporal workers and activities of fact, and the runners that hold a run's sandbox. It runs the project workflows
built with `fact-sdk`, and starts the coding agents through `fact-harness`.

One package, two roles of `python -m fact.worker --role <role>`:

- `runner`: a machine that hosts its pools' projects and their workspaces. `fact runner` starts it.
- `github-job`: one GitHub Actions job that serves one run.

No role holds the GitHub App key or the service token.

`fact dev` starts the runner once it has a pool to serve, so you rarely start one by hand. Never start a second worker
on the running factory's data folder.

## How it works

| Topic | Page |
| --- | --- |
| Roles, queues, control activities and their credentials, heartbeats | [Workers](../docs/as-built/workers.md) |
| Loading `.fact/`, new config versions, refused versions | [Workflow versions](../docs/as-built/workflow-versions.md) |
| Workspaces, the `local` runner, slots, git in a clone | [Runners](../docs/as-built/runners.md) |
| The `docker` runner, images, the repository cache, chats | [Sandboxes](../docs/as-built/sandboxes.md) |
| A run on GitHub Actions | [GitHub runners](../docs/as-built/github-runners.md) |
| Worker generations and upgrades | [Upgrades](../docs/as-built/upgrades.md) |
| The agent step and its outcomes | [Agent sessions](../docs/as-built/agent-sessions.md) |
| The harness protocol and each harness | [Harnesses](../docs/as-built/harnesses.md), [harness adapters](../docs/as-built/harness-adapters.md) |
| The push, its secret check, checkpoints | [Pushes](../docs/as-built/pushes.md) |
| PRs, CI, reviews, merging | [Change sets](../docs/as-built/change-sets.md) |
| The `Script` step's protocol | [Script steps](../docs/guides/script-steps.md) |

## Test it

```bash
uv run pytest worker/tests/test_runner_slots.py
uv run pytest worker/tests -k loader
```

Run the tests of what you changed; the full suite is CI's. The rules for tests are in [the testing
guide](../docs/guides/testing.md).

- Tests that need a real Temporal start the dev server, so the `temporal` CLI must be installed. They fail without it,
  they do not skip.
- Tests of the `docker` runner need Docker with Linux containers, and skip without it. Others fake the `docker` CLI
  (`tests/docker_fake.py`).
- A test of the standard workflow runs `.fact/workflows/standard.py` in a time-skipping Temporal environment, with fake
  activities registered under the real names. The fakes are in `tests/standard_fakes.py`, the helpers in
  `tests/standard_harness.py` and the shared inputs in `tests/standard_inputs.py`.
- Helper modules are imported by bare name, as `tests/conftest.py` puts `worker/tests` on `sys.path`.
- A fake gate answers from inside the fake `record_gate_opened`. Otherwise the time-skipping server, with nothing
  scheduled while the test awaits the result, jumps straight to the workflow's timeout.
- Use the harness's worker `OPTIONS`: its short heartbeat throttle makes a cancellation reach the activities quickly.
- No workflow history is committed. A run stays on the build that started it, so a changed workflow never replays an
  older history. A test replays the history it has just made, to check the workflow is deterministic.
- The agent step is tested with a fake harness program that speaks the protocol (`tests/fixtures/fake_harness.py`).

## Rules for a change

### Activities

- Every activity has an `ActivitySpec` in `core/src/fact/core/activity_specs.py`, or the worker refuses to register it.
  One with an effect outside its run says `external=True`.
- Names and input models live in `fact.core`. Nothing in `fact.sdk` imports `fact.worker`.
- An activity never heartbeats itself. It hands progress to `heartbeats.report`.
- No activity runs longer than one poll. A wait is polls with timers or retries between them. The one exception is
  `wait_for_answer`, which polls inside one long activity until a maintainer answers.
- No activity, harness or helper reads a run's experiments. Workflow code reads them and passes what a step needs.
- A refusal or a failure the workflow handles is an `ApplicationError` or a returned outcome. Any other exception is
  reported as a bug.
- An activity checks the factory API's answer with `fact.worker.factory_api.accepted`, and passes a `GitHubError` to
  `fact.worker.github_errors.raise_for_github`. It never lists final statuses of its own; a status with a meaning of its
  own is read first ([refused calls](../docs/as-built/workers.md#refused-calls)).
- A control activity that posts carries a hidden marker, so a retry never posts twice.

### Credentials

- A runner holds no App key, service token or storage credential. It gets its tokens through the API.
- A control activity of a project never names the App, the service token, or `source_for` without `app=`.
  `tests/test_control_credentials.py` checks it.
- Nothing but the run id, step names, outcomes and exit codes reaches a GitHub job's public log.
- A secret scan that cannot run fails: nothing is pushed unchecked, and nothing is uploaded unscrubbed.

### Workspaces and git

- Every step that runs git in a run's clone is in the `workspace` zone and goes through `Runner.exec` and `fact_git`. No
  `control` activity opens a path of `WorkspaceHandle.repos`.
- A runner keeps no lock and no registry in memory. Locks are OS file locks.
- Only fact writes the shared repository cache, in a step with no agent session, and it trusts nothing it finds there.
- Never force-push. A rejected push is someone else's work. The default branch is never pushed.
- A push goes to the repository's URL, never to a remote's name. The write token is in that command's environment alone,
  never in its arguments or a config file, and is revoked after.
- A body over GitHub's limit fails the step. fact never cuts it.

### Agents and harnesses

- The worker knows the harness protocol and imports nothing of a harness.
- The exit code alone never makes an agent step pass.
- A live agent is asked to stop, never killed by its recorded pid.
- Usage is recorded as the harness returned it, or as a script's `usage` events add up, and the worker estimates
  nothing. An unknown cost is NULL, never 0.

### People and the machine

- Only maintainers' reviews and comments count. A failed permission lookup fails the attempt, never counts the author.
- The keep-awake hold lives with its thread. Never set it through `asyncio.to_thread` or an executor.
