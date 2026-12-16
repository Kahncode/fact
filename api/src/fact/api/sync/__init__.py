"""
The task sync job: keeps the task mirror (`fact.api.mirror`) current in the background, without webhooks.

`python -m fact.api.sync --max-seconds N` runs one time-boxed pass (`run.sync_pass`) and exits, so two never overlap:
`fact dev` starts it every `task_sync.dev_interval_seconds` (2 minutes) with `task_sync.dev_max_seconds`; hosted, a
cron. See `docs/spec/task-mirror.md`, Task mirror and task sync.
"""
