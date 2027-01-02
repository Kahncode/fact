# Telemetry

How fact's own bugs, its services' health and the use of the product are followed: errors and monitors in Sentry,
product events in PostHog. What a run records about itself is in [observability](observability.md).

The two tools serve different jobs. Sentry groups and traces errors better than PostHog's error tracking and has an
uptime monitor. PostHog is the product analytics.

Both start on their free plans, and fact is built to stay on them: no paid add-on, no feature that needs a pay-as-you-go
budget. A plan is raised when its limits stop fact from seeing what it needs, not before.

Why: spending is kept under control while there are few users. A quota that runs out drops data until the month resets,
which is better than a bill nobody chose.

## Third-party services

fact is the only scheduler of its own work. It reaches another service in one of two ways: a [scheduled
task](scheduled-tasks.md) of its own polls it, as the error report reads Sentry, or the service pushes to fact through a
webhook. fact never relies on another product's cron, check-ins or automation to get its work done.

The one exception is watching fact itself. A factory that is down cannot say so, so a single probe outside fact checks
its health: [monitors](#monitors). Why: [fact is its own scheduler](../adr/2026-12-24-fact-is-its-own-scheduler.md).

OpenTelemetry to a backend chosen later is more work for no gain.

Both are in the EU, and both are off without their keys.

## Errors, monitors and alerts

fact's own bugs go to Sentry, so the errors that unreviewed code causes are seen and become work. Logs stay JSON in
Railway.

Sentry is where errors are grouped, searched and traced. Nothing in fact reads it but the error report.

### What is an error

An error is an exception fact's own code did not expect: a fact bug.

A step's typed outcome is never one: a red check, an agent that failed or was refused, a script that exits 1, a merge
conflict, a refused push. Those show on the run.

| Source | What it reports |
| --- | --- |
| `api` | Unhandled exceptions in a request, with the request's id, and logged errors that carry an exception |
| `foreman` | Exceptions that escape a pass, and logged errors that carry an exception |
| Runners, on users' machines | The same, for fact's runner code only. Never anything of the project's code, its commands or its agents |
| Web UI | Uncaught errors, unhandled rejections, and API calls that failed with a 5xx or a network error. A 4xx is a refusal the page shows, not a bug |

Every event carries the environment, the release and, where they apply, the run, the request, the project and the
workflow.

The UI's source maps are uploaded at the deploy, so its stack traces read as source.

Nothing is sent without a configured address, so development, self-hosted factories and tests send nothing.

### What is sent, and what never is

An event is the exception's name, its message, its stack trace, the tags above and the log lines before it.

Never sent: local variables, request or response bodies, cookies, headers and user emails.

Every message passes the process's secret scrubber, over the secrets that process holds, before it leaves.

An exception's message may still name a task or a file. That is accepted, since it is what makes the bug fixable.

### Runners report by default

A runner reports to the factory it serves, and its owner can turn that off with `sentry.report_errors: false` in the
runner home's `fact.yaml`. `fact runner status` says whether it is on.

### Configuration

The API's version route gives the Sentry address and environment, and PostHog's key and host. Both are public by design,
and one answer configures the UI and every runner of an environment.

### Tracing

Tracing is light at first: one in ten of the hosted API's requests and of the foreman's project passes
(`sentry.traces_sample_rate`), each with its database queries as spans. The foreman's look for due work, every few
seconds, is never traced: thousands of traces a day that show nothing.

Runners trace nothing. Their errors still report, and what they cost the factory shows on the API's side. Spans from
users' machines would spend the plan's shared span quota.

A trace that follows one run from the UI through its workflow to the runner waits until the errors are under control.

### Monitors

One uptime monitor in Sentry checks the factory's health every minute, on `GET /health/factory` at the API's public URL.
It is the only monitor, and it is set up once in Sentry by hand. fact sends Sentry no check-in.

The API answers that route from what it can see:

| Part | Up when |
| --- | --- |
| `database` | The database answers |
| `temporal` | Temporal answers its health check within about 3 seconds |
| `sync` | No live project is more than 30 minutes past due for its [pass](task-mirror.md#the-foreman). With no live project it is up |

All up answers 200. Any part down answers 503. The body names each part with `ok` or `down`, and nothing else: no time,
version or error. The route is public, so any uptime checker can call it without a secret, a self-hosted factory's
included.

Why one probe that the API answers, rather than check-ins from each service: the free plan has one cron and one uptime
monitor, and the API can read every part itself. The `sync` part reads when each project's last pass started, which the
database keeps, so a stopped foreman shows without it sending anything. A request reads one indexed value and calls
Temporal once, so a probe a minute costs nearly nothing.

`/health` stays shallow, always 200 while the API serves. It is Railway's deploy check, and a late sync must not fail a
deploy of an API that has nothing wrong with it.

Runners have no monitor: a pool with no runner connected is already its [project's problem](project-problems.md), in its
banner and on Home.

### Alerts

An alert is a message pushed to a person with the UI closed. Only the uptime monitor going down, or up again, alerts, by
Sentry's email to the plan's one user.

A new error, a regression or a spike never does. An alert on every new bug would be spam, and a bug is work, which
belongs in the tracker.

### The error report

fact's own project has a scheduled task that turns errors into work. It has the shape of the [sanity
reports](#sanity-reports): daily, a script first, an agent only on a finding.

The script reads the issues that are new or growing in production since its last day, with a read-only Sentry token from
the runner's environment. With none, no agent starts. The agent never holds that token.

An agent reads them as untrusted data, since an exception's message can carry text an outsider sent. It groups them by
cause, reads the code, checks the open tasks so as not to file a bug twice, and files one `fact:idea` per real bug.

Each idea has its Sentry link, its counts, when it was first and last seen, and where in the code it fails. Each shows
in the Inbox.

An error that is not a bug, such as an expected failure logged as an error, is filed too, as a task to log it lower. Its
noise hides the real ones.

A day with nothing new starts no agent and ends `nothing_to_do`.

### The error quota

Errors, spans and logs each have their own monthly quota (5,000 errors, 5M spans and 5 GB of logs on Sentry's free
plan). Every source shares the errors' quota: the API, the foreman, the UI and the runners on users' machines. Once it
is used up, Sentry drops the rest until the month resets. A burst of one bug can fill it, but that bug is then already
seen, and the error report files it.

## Sanity reports

A sanity report is a scheduled task of fact's own project that looks at what a hosted service costs and how it is used,
and files one `fact:idea` per real cause: work sent too often, reads that return too much, slow queries, growth nobody
chose. There is one per provider: the Supabase sanity report and the Railway sanity report.

Each runs daily, as a script first. The script reads the provider's numbers and judges them against fixed thresholds.
Only when something crosses one does an agent start: it reads the findings as untrusted data, finds the code that causes
each, checks the open tasks so as not to file a cause twice, and files an idea with the numbers and where in the code it
comes from. A day with no finding starts no agent and ends `nothing_to_do`.

Why a script first: most days find nothing, and a script costs no tokens, so the report can run every day and catch a
regression before a monthly quota runs out.

The script is a file of fact's repository, run read-only in its clone (`writes=False`): it only reads APIs. It reads
with a credential from the runner's environment, read-only wherever the provider offers one, given to its command alone
([script secrets](workflow-sdk.md#project-step-types-run-outside-the-factory)). The agent never holds it. The agent
after it gets the usual read-only checkout, to find the code behind each finding.

The reports share one workflow class, `SanityReport`: a script step, then an agent step only when the script's typed
output holds a finding. Each report is a small subclass registered as its own workflow (`supabase_sanity`,
`railway_sanity`, `error_report`) that sets only its script and the secrets it names. Its schedule file names that
workflow and the agent's prompt. The findings reach the prompt wrapped as untrusted data, since they carry the
providers' text: an exception's message, a query.

Why subclasses: a schedule passes no parameters to its workflow, and the part that differs per report is code, its
command and secrets. A schedule field for workflow input would change the `.fact/` schema for one user.

The agent files ideas (`fact:idea`), not planned tasks as the stock `report` workflow does: a finding is a lead to
check, not agreed work.

The ideas are public issues, with their numbers, costs and the providers' text. fact is developed in the open, and what
its hosting costs and how it runs are not secrets.

Each report's thresholds and budgets are constants in its script, changed by a commit like any config. The reports,
their schedules and their workflows are in fact's own `.fact/`, never in fact's built-in workflows: they read the hosted
factory's providers and mean nothing to another project.

Why: the hosted database went over its egress quota several times, each time from one design that read too much too
often ([scale](overview.md#scale)). Neither Sentry nor PostHog sees it: PostHog records product events, and Sentry
traces a share of requests and counts no bytes. The providers already keep the numbers. The query-count tests stop a
regression before it merges; the reports catch what they do not cover.

### The Supabase sanity report

It covers every Supabase service fact uses: the database, Storage (the runs' logs and transcripts), Auth and logs.

| Source | What the script reads |
| --- | --- |
| Usage meters, per day over the last 31 days | Egress, in all and per service (the database's pooler, Storage, Auth and the others), database size, storage size, monthly active users, logs ingested |
| The subscription | The billing cycle's start and end, and what the plan includes of each meter |
| Request counts | Auth, REST, Realtime and Storage requests over time |
| Performance advisors | The lints: a missing index, an unused index, a health or security warning |
| `pg_stat_statements` | Each query's shape, how many times it ran, the rows it returned and its time, since the statistics were last reset |

A finding is any of:

- a meter whose last day is more than 50% above its 7-day average, egress judged in all and for each service, above a
  minimum amount;
- egress on course to pass 80% of what the plan includes, by the end of the billing cycle, cached and uncached each
  against its own quota;
- a new advisor lint;
- a statement over a share of all calls or all rows (20%), or over a rate of calls per hour.

Why egress per service: the total does not say where to look. The database's egress comes from queries, Storage's from
files read back, and each is a different design to fix.

Why the billing cycle and not the month: the quota resets at the cycle's end, which falls on any day. Reading the quota
from the subscription keeps it right when the plan changes.

Rows returned stand in for bytes sent, since Postgres counts no bytes per query. Rates are counted from the statistics'
last reset, so no snapshot is kept between runs.

The agent judges whether a statement's count is excessive for the work behind it: a statement that runs once per open
page every few seconds, or once per task on each event, is a design to fix even when the database keeps up. Each
excessive one is an idea.

The usage meters, request counts and advisors are read with a Supabase access token that holds only `billing_read`,
`analytics_usage_read` and `advisors_read`. The usage meters and the subscription need `billing_read`. The statements
are read through a Postgres role of its own, granted `pg_read_all_stats` and no table. Values in a query are replaced by
placeholders, so the statistics hold no data.

### The Railway sanity report

It covers each Railway service of the hosted factory, by the same pattern.

| Source | What the script reads |
| --- | --- |
| Metrics, per service per day | CPU, memory, network egress, volume size |
| Deployments | The ones that crashed or restarted |
| Usage | The month's estimated bill |

A finding is any of:

- memory that climbs day after day, a leak;
- a service that crashed or restarted;
- egress or CPU more than 50% above its 7-day average;
- a volume more than 80% full;
- an estimated bill on course to pass the month's budget, $10.

The budget is what the hosted factory should cost, well under the hard usage limit set in Railway's billing ($50). While
the bill runs above it, the agent looks for the service and the design that drive it.

Railway has no read-only token. The script reads with a project token scoped to the `production` environment, which
reaches nothing else.

## Product analytics

PostHog measures how people use fact, to see where they stop and what keeps them: the way from New project to the first
merged change set, the time to answer in the Inbox, and retention against what their runs did.

### Mostly from the backend

The API captures product events where the facts happen, after the transaction that records them commits. They are
complete, not lost to ad blockers, and joined to people. Capture is best effort and never fails a request.

An event's person is the signed-in user by fact's user id, never an email. Its project is a property, `project`. Work
the scheduler starts has the project and no person.

The project is a plain property, not a PostHog group: groups are a paid add-on, and a property already filters and
breaks events down by project. Groups come back when charts per project, such as retention by project, are worth paying
for.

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

The UI sends only page views, by route template such as `/projects/:project/runs/:run`, with the same person. No
project, task or run name leaves the browser.

There is no automatic capture and no session replay.

A signed-out visitor of a public project is counted without cookies.

The site keeps no analytics: [site](site.md).

## Still open

- Whether Sentry's free plan lets a read-only token list issues. Its pricing pages disagree ("API access" on all plans,
  "API: No" in the free column). The error report needs it; a person checks it once while setting Sentry up.
- Whether a Railway project token can read Railway's metrics and usage. The CLI's own login is refused on them. A person
  checks it once with the token made for the Railway sanity report.
