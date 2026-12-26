"""
The task sync service: keeps the task mirror (`fact.api.mirror`) current with what no webhook told.

`python -m fact.api.sync` stays up (`service`) and gives each project a pass of its own (`project_pass.pass_project`)
when it is due (`due`): every `task_sync.interval_seconds` (hosted: an hour; `fact dev` passes
`task_sync.dev_interval_seconds`), or at once when it goes live (`first_sync`). A pass holds its project (`hold`), so it
never has two at once. The service also reads what is left on the to-read list (`read_list`), as the API does after a
webhook. `--once` gives every project one pass and exits. See `docs/spec/task-mirror.md`, The sync job.
"""
