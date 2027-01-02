# Temporal as the workflow engine

fact's runs last from minutes to weeks, loop, wait for people and must survive restarts. Temporal runs them, through its
Python SDK: workflows are Python code, and every agent call, command and API call is an activity. Retries, timers,
durable state and waiting for a person come built in, it runs locally as one process, and its Web UI shows every run.

## Considered options

Restate, DBOS, Hatchet and Inngest are lighter. DBOS keeps its state in Postgres, which would sit well with Supabase.
Temporal was picked for its maturity, its Python SDK, its Web UI and its integration with the Claude Agent SDK.

## Consequences

- Workflow code is replayed, so it does no I/O and reads no clock or randomness; every side effect is an activity.
- Payloads and history have hard limits, so logs, transcripts and diffs go to the artifact store and only references
  travel.
- A Temporal server runs beside the API and the workers.
