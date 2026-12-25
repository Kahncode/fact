"""
The task sync service: keeps the task mirror (`fact.api.mirror`) current with what no webhook told.

`python -m fact.api.sync` stays up (`service`): a full pass (`full_pass.sync_and_start`) every `task_sync.interval_seconds`
(hosted: an hour; `fact dev` passes `task_sync.dev_interval_seconds`), never two at once (`lease`), and the first sync of
each project that went live (`first_sync`). It reads what is left on the to-read list (`read_list`), as the API does
after a webhook. `--once` runs one pass and exits. See `docs/spec/task-mirror.md`, The sync
job.
"""
