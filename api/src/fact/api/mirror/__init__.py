"""
The task mirror: fact's copy of its projects' tasks in the database (`task-mirror.md`, Task mirror and task sync).

`save` writes issues read from GitHub, only what differs, `store` finds and removes rows, `links` reads what names what,
`compute` holds the rules of what each waits on and its gate, `derived` applies them after a change to the rows
`affected` says it can move, `graphql` reads issues with their relations, `hydrate` re-reads one task
(`POST /api/v1/tasks/{key}/hydrate`) and `repos` names the task repositories projects sync. The sync job
(`fact.api.sync`) keeps it current in the background.
"""
