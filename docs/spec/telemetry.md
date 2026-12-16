# Telemetry

How fact's own bugs, its services' health and the use of the product are followed: errors and monitors in Sentry, product events in PostHog. What a run records about itself is in [observability](observability.md).

The two tools serve different jobs. Sentry groups and traces errors better than PostHog's error tracking and has uptime and cron monitors. PostHog is the product analytics.

OpenTelemetry to a backend chosen later is more work for no gain.

Both are in the EU, both are off without their keys, and the app's privacy notice names both.

## Errors, monitors and alerts

fact's own bugs go to Sentry, so the errors that unreviewed code causes are seen and become work. Logs stay JSON in Railway.

Sentry is where errors are grouped, searched and traced. Nothing in fact reads it but the weekly error report.

### What is an error

An error is an exception fact's own code did not expect: a fact bug.

A step's typed outcome is never one: a red check, an agent that failed or was refused, a script that exits 1, a merge conflict, a refused push. Those show on the run.

| Source | What it reports |
| --- | --- |
| `api` | Unhandled exceptions in a request, with the request's id, and logged errors that carry an exception |
| `control-worker`, `sync` | Exceptions that escape an activity, a workflow task or a pass, and logged errors that carry an exception |
| Runners, on users' machines | The same, for fact's runner code only. Never anything of the project's code, its commands or its agents |
| Web UI | Uncaught errors, unhandled rejections, and API calls that failed with a 5xx or a network error. A 4xx is a refusal the page shows, not a bug |

Every event carries the environment, the release and, where they apply, the run, the request, the project and the workflow.

The UI's source maps are uploaded at the deploy, so its stack traces read as source.

Nothing is sent without a configured address, so development, self-hosted factories and tests send nothing.

### What is sent, and what never is

An event is the exception's name, its message, its stack trace, the tags above and the log lines before it.

Never sent: local variables, request or response bodies, cookies, headers and user emails.

Every message passes the process's secret scrubber, over the secrets that process holds, before it leaves.

An exception's message may still name a task or a file. That is accepted, since it is what makes the bug fixable.

### Runners report by default

A runner reports to the factory it serves, and its owner can turn that off with `sentry.report_errors: false` in the runner home's `fact.yaml`. `fact runner status` says whether it is on.

### Configuration

The API's version route gives the Sentry address and environment, and PostHog's key and host. Both are public by design, and one answer configures the UI and every runner of an environment.

### Tracing

Tracing is light at first: one in ten of the hosted API's requests (`sentry.traces_sample_rate`), and the workers' activities as spans tagged with their run.

A trace that follows one run from the UI through its workflow to the runner waits until the errors are under control.

### Monitors

Sentry checks what a person must hear about at once.

| Monitor | Checks | Down when |
| --- | --- | --- |
| Uptime: `api` | The API's health on its public URL | It fails or times out |
| Cron: `sync` | Each task sync pass, at its start and its end | A pass errors, or none started for 10 minutes |
| Cron: `control-worker` | A check-in every 5 minutes, sent only after a call to Temporal succeeded, so it also tells that Temporal answers | No check-in for 15 minutes |

The code that checks in declares the cron monitors, so no one creates them by hand. The uptime monitor and the alert rules are set up once in Sentry.

Runners have no monitor: a pool with no runner connected is already its project's problem, in the Inbox.

### Alerts

An alert is a message pushed to a person with the UI closed. Only a monitor going down, or up again, alerts, by Sentry's email.

A new error, a regression or a spike never does. An alert on every new bug would be spam, and a bug is work, which belongs in the tracker.

### The weekly error report

fact's own project has a scheduled task that turns errors into work, run unattended like the other reports.

A step reads the issues that are new or growing over the last week in production, with a read-only Sentry token from the runner's environment. The agent never holds that token.

An agent reads them as untrusted data, since an exception's message can carry text an outsider sent. It groups them by cause, reads the code, checks the open tasks so as not to file a bug twice, and files one `fact:idea` per real bug.

Each idea has its Sentry link, its counts, when it was first and last seen, and where in the code it fails. Each shows in the Inbox.

An error that is not a bug, such as an expected failure logged as an error, is filed too, as a task to log it lower. Its noise hides the real ones.

A week with nothing new files nothing and ends `succeeded`.

## Product analytics

PostHog measures how people use fact, to see where they stop and what keeps them: the way from New project to the first merged change set, the time to answer in the Inbox, and retention against what their runs did.

### Mostly from the backend

The API captures product events where the facts happen, after the transaction that records them commits. They are complete, not lost to ad blockers, and joined to people. Capture is best effort and never fails a request.

An event's person is the signed-in user by fact's user id, never an email. Its group is the project. Work the scheduler starts has the project and no person.

Properties are ids, enums, counts and durations only, never a title, body, message, path or code.

| Event | Properties |
| --- | --- |
| `project_registered`, `project_activated` | Onboarding choices |
| `run_started` | Trigger, workflow, how the pool runs |
| `run_ended` | Outcome, workflow, machine and wall time, cost bucket, steps, attempts, how the change set's merge was reviewed |
| `gate_answered` | The need (`action`, `instruction`), the answer, time open |
| `inbox_item_resolved` | Which notification, how (answered, read, by itself), time open |
| `task_marked_ready`, `task_dropped`, `task_released` | Time since the task was created |
| `chat_message_sent`, `plan_committed` | Turns, tasks created |
| `change_set_merged` | How it merged, time from the run's start |

This table is the catalogue. An event not in it is not sent, so adding one is a change to this section.

### From the UI

The UI sends only page views, by route template such as `/projects/:project/runs/:run`, with the same person. No project, task or run name leaves the browser.

There is no automatic capture and no session replay.

A signed-out visitor of a public project is counted without cookies.

The site keeps no analytics: [site](site.md). The app's privacy notice says what is collected.
