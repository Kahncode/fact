"""
The task mirror: fact's copy of its projects' tasks in the database (`task-mirror.md`, Task mirror and task sync).

`store` finds and removes rows, `links` reads what names what, `compute` holds the rules of what each waits on and its
gate, `derived` applies them after a change to the rows `affected` says it can move, `graphql` reads issues with their
relations, `to_read` is the list of the issues to read again, and `repos` names the task repositories projects sync.
Webhooks and the task sync (`fact.api.sync`) keep it current through that list.

The writes that also send or resolve notifications are `fact.api.mirror_writes`. Notifications read the mirror, so
nothing here imports either (`docs/spec/overview.md`, Code depends one way).
"""
