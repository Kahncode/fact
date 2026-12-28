"""
The foreman: the always-on service that does what fact must do without being asked (`docs/spec/task-mirror.md`).

`python -m fact.api.foreman` stays up (`service`) and gives each project a pass of its own (`project_pass.pass_project`)
when it is due (`fact.api.sync.due`): every `foreman.interval_seconds` (hosted: an hour; `fact dev` passes
`foreman.dev_interval_seconds`), or at once when it goes live (`fact.api.sync.first_sync`). A pass runs the task sync,
closes and restarts runs (`closed_runs`, `lost_runs`, `orphans`), then starts the next ones. The foreman also reads what
is left on the to-read list (`read_and_start`), as the API does after a webhook. `--once` gives every project one pass
and exits.

It uses the sync (`fact.api.sync`), which never imports it, the scheduler or anything that starts a run.
"""
