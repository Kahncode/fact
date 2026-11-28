"""
The task mirror: fact's copy of its projects' tasks in the database (`12-integrations.md`, Task mirror and task sync).

`store` writes rows, `compute` recomputes what each waits on and its effective priority, `graphql` reads issues with
their relations, `hydrate` re-reads one task (`POST /api/v1/tasks/{key}/hydrate`) and `repos` names the task
repositories projects sync. The sync job (`fact.api.sync`) keeps it current in the background.
"""
