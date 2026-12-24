"""
The task sync service: keeps the task mirror (`fact.api.mirror`) current in the background, without webhooks.

`python -m fact.api.sync` stays up (`service`) and gives each project a pass of its own (`project_pass.pass_project`)
when it is due (`due`): every `task_sync.interval_seconds` (hosted: an hour; `fact dev` passes
`task_sync.dev_interval_seconds`), or at once when it goes live (`first_sync`). A pass holds its project (`hold`), so it
never has two at once. `--once` gives every project one pass and exits. See `docs/spec/task-mirror.md`, The sync job.
"""
