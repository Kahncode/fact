# Observability

What fact records about itself: logs, the request log, ids that follow a call across processes, error reports to Sentry, the factory's health, and product analytics to PostHog.

What a run did is not here: each step attempt has a database row with its times, tokens and cost ([database](database.md)) and files with its output ([artifacts and streams](artifacts-and-streams.md)).

## Logging

Every process logs through `fact.core.logging` (structlog over the standard library). `configure_logging` is called once at process start, after any stream redirection, and writes to stdout.

In `local` and `test` the output is for a console; elsewhere each line is JSON carrying its call site. Console tracebacks never show local variables, which hold tokens. In `test` they are plain, not Rich's: Rich takes about 0.5 s of CPU for one, enough for a workflow logging it to pass Temporal's 2 s deadlock limit on a busy machine.

Records from libraries (uvicorn, temporalio) go through the same processors. uvicorn runs without its own log configuration and access log, so one pipeline owns every line and no request is logged twice.

`httpx`, `httpcore`, `hpack`, `aiosqlite` and `sse_starlette` log only warnings and errors at any level: they otherwise write a line per request, connection step, query or event sent.

`log_level` sets the level. Unset, it is DEBUG in `local` and `dev` and INFO in `test` and `production`.

With `log_gcp`, JSON lines use Google Cloud Logging's fields: `message`, `severity` and `httpRequest`. Bodies, query and headers stay top-level fields, since `httpRequest` accepts only its own.

`bind_run(run_id, step_id)` puts both ids on every line of its block.

## Request log

The API writes one `request_completed` line per request: method, path, query, headers, status, two durations, and JSON bodies up to 8 KiB. `/health` and `/health/factory` are not logged. A request the client cancelled before a response is logged as 499.

`processing_time` ends with the response's last body chunk: what the client waited for. `total_time` ends when the app returned, background tasks included. With one number, a task page whose background hydrate is slow would look slow itself.

Any header, query parameter or JSON key whose name looks secret is masked, however it is spelled (`access_token`, `accessToken`, `X-Access-Token`). Names holding `token`, `secret`, `password`, `jwt`, `signature`, `cookie` and the like match.

Numbers under a name holding `tokens` stay readable, since `input_tokens` is a count. A validation error's rejected value is masked when its field is secret or when the whole body was refused as text.

The byte paths log at debug level without headers or bodies: the presigned and artifact routes, every runner route (the heartbeat included) and the step output streams. They are thousands of requests a day whose bodies are files, and at INFO their lines are not written at all. An open tab's word of what it shows (`/account/views/`), sent twice a minute, logs the same way.

`FACT_LOG_LEVEL=DEBUG` shows them with their timings.

The middleware is plain ASGI rather than Starlette's `BaseHTTPMiddleware`: that keeps the bound ids in scope around the whole app and lets it see response bodies as they stream.

An unhandled exception answers a JSON 500 with its `request_id`, and the error's text in `local` and `test` only. The handler runs outside the middleware, where the bound id is already gone, so it passes the id by hand.

## Request ids

Every request has an `X-Request-ID`. The API keeps the caller's when it is short and plain (letters, digits, `.`, `_`, `-`, up to 128), else makes one, and returns it on the response.

In a worker, each activity attempt binds its own id, `<run id>.<activity>.<activity id>.<attempt>`, and sends it on its calls to the API. One search then finds both sides of a call, and the API's line alone names the run and the activity.

The id goes to the API's origin only, never to GitHub, Supabase or a presigned storage URL, though the same client may call them.

## Error reports

fact's own bugs go to Sentry when a DSN is set (`sentry.dsn`); without one nothing is initialised or sent, as in dev and tests.

An error is an exception fact's code did not expect. A refusal (a 4xx, an `ApplicationError`), a cancellation, a step's typed outcome such as a red check or a failed agent, and an `error` line without an exception never report.

| Source | Reports |
| --- | --- |
| API, task sync | Unhandled exceptions, and `error` log lines with an exception. |
| Runner | An exception escaping an activity, a failed workflow task, a [workflow code error](run-lifecycle.md#workflow-code-errors), and `error` lines with an exception, only when the innermost in-app frame is a `fact.*` module, or a file of `stock` or of the built-in workflows: never a project's workflow code, its commands or its agents. |
| Web UI | Uncaught errors, unhandled rejections, and API calls that failed with a 5xx or a network error. |

Events carry the release (fact's version and SHA), the environment (`sentry.environment`, else the factory's `env`) and, where known, the run, step, request, project, workflow and activity as tags.

Bodies, headers, cookies, query strings, local variables and people never leave. A breadcrumb keeps a log line's event name alone. Every remaining string passes the [scrubber](secrets.md) over the secrets the process holds and those it was given since it started.

Requests, activities and the task sync's project passes are traced at `sentry.traces_sample_rate` (0 by default: none), with their database queries as spans. No trace header goes on calls out.

Sentry makes a trace of any query run outside one, so the task sync names the one trace it starts (`only_trace` in `fact.core.error_reports`) and its look for due work, every few seconds, is never traced. Each pass gets a new trace id, as Sentry samples by that id: passes sharing the process's one would be all kept or all dropped. It has no parent span either: a pass starts while the service takes the next project, and under that untraced query it would be dropped.

A runner has no DSN of its own: it reads the factory's from `GET /api/v1/version` every `upgrade.poll_seconds`, so a DSN set, changed or removed there reaches running runners within a minute. `sentry.report_errors: false` on the runner's machine turns its reports off.

The UI reads the same answer at load. Its failed-call reports carry the method, the route template, the status and the response's request id, and group by route and status rather than by filled path.

The UI's build uploads its source maps for the release when `SENTRY_AUTH_TOKEN` is set, and deletes them from the build. Without the token nothing is uploaded.

## The factory's health

`GET /health/factory` says whether the factory's parts are up, for one uptime probe outside fact (`fact.api.factory_health`). It is public, answers 200 when every part is `ok` and 503 when one is `down`, and its body has only the three parts.

| Part | How it is checked |
| --- | --- |
| `database` | A `SELECT 1` answers |
| `temporal` | Temporal's own health check answers that it serves |
| `sync` | No live project that is not quiet is more than 30 minutes past `projects.sync_due_at`, which is indexed: one query (`fact.api.sync.due.any_late`) |

The parts are checked at once, each within 3 seconds. With the database down, `sync` cannot be read and is down too. Why a part is down is a `factory_part_down` warning in the API's logs, never in the answer.

`GET /health` stays 200 while the API serves, whatever else is down: it is the deploy's check.

## Product analytics

fact's product events go to PostHog when `posthog.api_key` is set, to its EU cloud unless `posthog.host` says otherwise. Without a key no client is created.

`AnalyticsEvent` (`api/src/fact/api/analytics.py`) is the whole catalog: projects registered and activated, runs started and ended, gates answered, inbox items resolved, tasks marked ready, dropped and released, chat messages sent, plans committed, and change sets merged. What each is for is in the spec's [telemetry](../spec/telemetry.md) page.

An event is captured in the transaction that records its fact, and sent by the session class once that transaction commits. A rollback drops it. Hooking the session puts that rule in one place instead of at every call.

A caller whose transaction already committed passes `analytics.COMMITTED` and sends at once. Sending is best effort: a failure is logged and never fails the request.

The person is fact's user id, never an email, and none for the scheduler's and the factory's work. The project's id is the plain property `project`, never a PostHog group, which is a paid add-on.

Properties are ids, enum values, counts and durations. A string in any property outside a fixed allowlist is dropped with an `error` log, so free text never leaves and no request fails over it. The tests' stand-in refuses it instead, so the mistake fails there. A cost goes out only as a bucket.

A task's age uses the tracker's creation time, not the moment the mirror first saw the task. `inbox_item_resolved` says whether the item was answered, read, or resolved by itself.

The UI sends pageviews alone, each as its route template (`/projects/:project/runs/:run`) with no page URL, title or referrer, so no project, task or run name leaves the browser. Autocapture, session replay, surveys and flags are off.

A signed-in person is identified by their user id; a signed-out visitor is counted without cookies.

`GET /api/v1/version` answers the DSN and the analytics key and host. They are public by design, which is how the UI and the runners learn them.
