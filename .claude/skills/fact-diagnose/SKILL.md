---
name: fact-diagnose
description: Diagnose a fact project, task or run from its link (UI project, run or task page, local or hosted, GitHub issue, run id): why it is empty, held, blocked, stuck, failed or waiting on a notification.
scope: project
argument-hint: "<project, run or task link>"
---

# Diagnose a fact project, task or run

The person pastes a link and wants a **diagnosis**: what state the project, task or run is in, why, and what unblocks it. Usually a notification brought them here, or a run sits in a state that looks wrong. Speed matters: get the snapshot, find the cause, say it.

This is **read-only** against the running factory (AGENTS.md, "Never touch the running factory"): GETs to its API, reads of its files, `temporal workflow describe/show`. Every action that changes something (Stop, approve a gate, release a hold, re-pin, restart) is the person's: recommend it, and do it only when they ask.

## Steps

1. **Snapshot.** Run, from the repository root:

   ```
   python -I .claude/skills/fact-diagnose/diagnose.py "<link>"
   ```

   It takes a UI link (`/projects/<p>/runs/<id>`, `/projects/<p>/tasks/<key>`, or any other page of a project), a GitHub issue URL, a run id or a task key, and prints the run (status, `end`, `needs`, PRs), the live status query, the steps, each step that did not pass with its outputs and log tail, the task (state, labels, `hold`, `hold_detail`), its runs, its open notifications, and the run's warning and error lines from `<data_dir>/run/*.log`. For a project link it prints the project, its onboarding, problems, workflows, tasks and open notifications instead. Defaults: API `http://127.0.0.1:8000`, data dir `~/.fact` with its `local-token` (`--api`, `--data-dir`).

   A link to the hosted factory (`https://app.sofact.dev/...`) is read there, with the person's API token in `FACT_API_TOKEN`. An issue URL, a run id or a task key is read locally: add `--api https://app.sofact.dev` when its project is hosted. Without the token the script says so: ask the person to create a Read one on the hosted factory's API tokens page. The hosted factory's logs are not on this machine, so no log line is printed.
   Done when the snapshot printed, or you know why it could not (API down: say "`fact dev` is not running" and read the files alone).

2. **Classify** the case with the table below, from the snapshot's fields. Done when one row fits, or none does and you have said which facts contradict each.

3. **Dig** where that row points until you hold the **root cause**: the line, field or event that explains the state, not a restatement of it ("needs_human" is a state; "`checks` ran out of fixes on a ruff error in `x.py`" is a cause). Read only what the row needs. Done when you can cite the evidence (a log line, a step output, a Temporal event, a label event) for the cause.

4. **Report**, short:
   - **Verdict**: one sentence, state and cause.
   - **Evidence**: the 2–5 lines or fields that prove it, with paths (`~/.fact/run/worker-75-...-runner.log`, step `checks#2`).
   - **Fix**: who acts and how (a button in the UI and where, a label on GitHub, a command for the person to run), and, when the cause is a bug in fact itself, offer to file it (`docs/guides/issues.md`) or fix it on a branch. On the deployed factory, the fix is a change to fact that gets deployed, never a workaround (AGENTS.md, "A problem on the deployed factory gets a real fix").

## Where to look

| State in the snapshot | Likely cause | Dig into |
| --- | --- | --- |
| Task `needs_human`, no run in progress, `task_held` notification | A run end held it (its last run's outcome says which), the failure cap (`failed_runs` = `max_failed_runs`), untrusted text (`hold_detail` names who and how), a parent or dependency in a repository no project syncs, or a person or the planner added `fact:needs-human` | The last run's `end` and failed step; the issue's comments and label events (`gh issue view <n> --comments`) |
| Task ready but not starting (`queue` not `running`, `hold` set) | `hold` names it: `paused`, `dependency`/`parent` (`waiting_on`), `cap`, `runners`, `incompatible`, `factory`, `failure_cap` | `GET /api/v1/scheduler/preview` (the pool's `hold`, connected runners, slots), `uv run fact scheduler status` |
| Run `waiting`, status `gate` set | A gate waits on a person (checks out of fixes, an agent's question) | The gate's details in the status query; the Inbox item; the question on the issue |
| Run `waiting`, status `waiting` "waiting for a free slot" | Pool full, every runner busy or gone, Docker down (`hold` on a `docker` pool), or the pool paused by the usage reserve | `GET /api/v1/projects/<project>/problems` (no runner, a runner's problem, a pause); scheduler preview's `requests` and pool load; `runner` log for heartbeat and Docker errors; `GET /api/v1/pools` (factory admin) for the pause |
| Run `waiting` at `wait_for_review` or `wait_for_ci` | Normal: a PR waits for a review or CI. Wrong only when GitHub already shows the event | The PR on GitHub (`gh pr view`, `gh pr checks`); webhook or poll lines in the `control` log |
| Run `running`, one step `running` for far longer than its peers | A hung command or agent session, a lost runner (no heartbeat), an activity retrying | That step's log tail and transcript; `temporal workflow describe -w <workflow_id>` (pending activities, attempt, last failure); the `runner` log; `docker ps --filter name=fact-run-<run id>` |
| Run open but nothing moves, no step running | No worker serves its version (`worker_version` absent from `uv run fact versions`), or the workflow is stuck on a failing activity or a non-determinism error | `temporal workflow show -w <workflow_id>` (last events, `WorkflowTaskFailed`); `fact versions`; the `control` log |
| Run `finished` `failed` or `needs_human` | `end.cause` and the last failed step say why (`end.stage`, `end.limit`) | That step's `outputs` (`summary`, `error`, `warning`, `outside_paths`, `refused`), log tail, transcript (`transcript.jsonl` under `~/.fact/step-logs/<run>/<stage>/<attempt>/`) |
| Run `stopped` | A person, an upgrade (`upgrade`, `breaking upgrade`), an idle or paused planning session, a discard | The handoff note (`handoff_ref`, under `~/.fact/artifacts/`); `fact-dev.log` around `ended_at` |
| `error` notification with a `refusal` (`version_refused`, `machine_refused`, `factory_refused`) | A `.fact/` version failed `fact.sdk.check` (`project`), GitHub access (`access`), a factory setting (`factory`), or the machine: clone, Docker, network (`machine`) | The notification body; `workflow_load_failed` lines in the newest `control` log. A runner of a project's pool sends its `machine` refusal to that project as a `runner_problem` (`machine_refused:<project>:<machine id>:<cause>`) |

The run's logs: step logs in `~/.fact/step-logs/<run id>/<stage>/<attempt>/` (`output.log`, `events.jsonl`, `transcript.jsonl`, `prompt.md`), the processes' logs in `~/.fact/run/` (`api.log`, `task-sync.log`, `fact-dev.log`, and `worker-<generation>-<sha>-control.log` / `-runner.log`; the run's generation is the one whose sha starts its `worker_version`). Log lines carry `run_id=<id>`: `grep <run id>` finds them.
