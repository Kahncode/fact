# fact is its own scheduler

fact runs its own recurring work as [scheduled tasks](../spec/scheduled-tasks.md) and its own loops. It never relies on
another product's cron, check-ins or automation for it. A third-party service is reached by a scheduled task that polls
it, or by the service pushing to fact through a webhook. The one exception is watching fact itself: a factory that is
down cannot say so, so a single uptime probe outside fact calls `GET /health/factory`, which the API answers from the
parts it can see (database, Temporal, the lateness of each project's sync pass).

## Considered Options

- **Sentry cron monitors, one per service, fed by check-ins** (built first, for `sync` and `temporal`). Rejected:
  Sentry's free plan has one cron monitor, so the second needed a paid plan. Each service would also have to send
  check-ins, and that duplicated what fact's database and Temporal already know.
- **No external probe, fact reporting its own outages in the Inbox.** Rejected: an Inbox item or a notification needs
  the API, the database and the sync job, which are exactly what can be down.

## Consequences

- Anything new to watch for liveness becomes a part of `/health/factory`, never a new monitor or check-in.
- The factory stays on Sentry's free plan, and any uptime checker works, not only Sentry's.
