"""
The task sync: the reading that keeps the task mirror (`fact.api.mirror`) current with what no webhook told.

One sync pass (`run.sync_pass`) reads one project: its tasks, pull requests, schedules and people's access. The foreman
(`fact.api.foreman`) runs it in each project's pass, and a catch-up of a quiet project runs it alone (`catch_up`). A
pass holds its project (`hold`), so it never has two at once. The sync never starts a run: it imports neither the
foreman, the scheduler nor `start_task` (an import-linter contract in `pyproject.toml`). See
`docs/spec/task-mirror.md`, The foreman.
"""
