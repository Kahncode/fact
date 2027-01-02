"""
The task mirror's writes that also send or resolve notifications (`task-mirror.md`, Task mirror and task sync).

`save` writes issues read from GitHub, only what differs, `hydrate` re-reads one task, `refresh` does it for
`POST /api/v1/tasks/{key}/hydrate` and commits, `change_write` writes what GitHub took when a person's read-back failed, and
`internal` reads and writes internal tasks, whose source is their rows.

Writes use notifications, and notifications read the mirror (`fact.api.mirror`), never the other way.
"""
