# Operate the hosted factory

What to do when something goes wrong across the hosted factory: halt it, stop its runs, and recover a lost database. The design is in [Operations](../spec/operations.md); setting the factory up is in [Deploy fact](deploy.md).

## Kill switch

A factory admin halts the factory, and can stop every open run, for a bad release, a runaway loop or an incident. Both are on Admin's **Danger zone** page, `https://app.sofact.dev/admin/danger-zone`.

When the UI is down, use the commands below with the service token. Set `FACT_SERVICE_TOKEN`, from your password manager, in the shell for these commands only.

A person's halt and release are in the audit log. The service token's are not, as the service is never an actor.

### Halt

```
curl -sS -X PUT https://api.sofact.dev/api/v1/admin/halt -H "Authorization: Bearer $FACT_SERVICE_TOKEN" -H "Content-Type: application/json" -d '{"reason": "a bad release"}'
```

Nothing new starts anywhere and no slot is granted: every start is refused, a person's included, and a run asking for a slot waits. Runs holding a slot go on. A scheduled task's fire is kept, and starts once the halt is released. A halt already set stays as it is.

### See the halt

```
curl -sS https://api.sofact.dev/api/v1/admin/halt -H "Authorization: Bearer $FACT_SERVICE_TOKEN"
```

It answers since when, by whom and why, or `null` while the factory is not halted.

### Stop all open runs

Halt first, or the scheduler starts new runs in their place.

```
curl -sS -X POST https://api.sofact.dev/api/v1/admin/runs/stop -H "Authorization: Bearer $FACT_SERVICE_TOKEN" -H "Content-Type: application/json" -d '{"reason": "an incident"}'
```

Each run is stopped as **Stop** does one: it pushes its work, writes its handoff note with the reason and holds its task. The answer lists the runs asked (`stopped`) and those Temporal refused (`failed`).

A run still not stopped after `upgrade.stop_limit` (10 minutes) can be terminated from its page, with Stop's **Terminate at once**.

### Release

```
curl -sS -X DELETE https://api.sofact.dev/api/v1/admin/halt -H "Authorization: Bearer $FACT_SERVICE_TOKEN" -H "Content-Type: application/json" -d '{"reason": "fixed in 0.24.1"}'
```

Work starts again at once, the fires kept during the halt included. It answers `204`.

## Backup and recovery

The factory database is the record: it is the one store backed up for recovery. Everything else is rebuilt from it, from GitHub and from the repositories. There is no point-in-time recovery and no copy on another provider.

| Store | Holds | Backup | Losing it |
| --- | --- | --- | --- |
| Factory database (Supabase) | The registry, roles, pool tokens, pending instructions, planning drafts, the audit log, runs, steps, costs and outputs | Supabase Pro's daily backups, kept 7 days | Up to 24 h of changes |
| Temporal's database (`temporal-db`) | Open runs' histories, closed workflows for 14 days, the scheduled tasks' Temporal Schedules, worker deployment versions | Railway's daily backups, kept about a week; recovery never depends on them | The runs in flight, which restart |
| Artifacts (Supabase Storage) | Logs, transcripts, saved agent sessions, handoff notes, deleted 30 days after their run ended (the note an open task's next run reads stays) | None: Storage is durable | History. A run whose saved session is missing opens a new one; its work is on its task branch |
| The `api` volume | Only caches and tools, with artifacts in Storage | None | Nothing |

Secrets are in Railway and in your password manager, and the Railway project is `.railway/railway.py`.

Of the changes lost with the factory database, tasks come back from GitHub and PR states from the foreman's passes. Notifications and costs are lost.

### Restore the factory database

For a lost database, or a bad change to undo:

1. In Supabase, **Database > Backups**, restore the newest daily backup that predates the problem, into the same project, so its URL and keys stay as they are. The API's requests fail while it restores.
2. Redeploy `api`, whose migrations bring the restored schema up to the deployed version.
3. Wait for one [pass of the foreman](#then-wait-one-pass-of-the-foreman).
4. Register again each project registered since the backup (**New project**).
5. Create again each pool token created since, and [give it to its runners](connect-a-runner.md#on-each-machine).
6. Revoke again each token revoked since: it is valid again.

### Bring up an empty Temporal

For a lost or corrupt `temporal-db`:

1. Redeploy `temporal-db` empty. After a disk fault, you may restore its own backup instead when it is minutes old: it only spares the restart of the runs in flight.
2. Redeploy `temporal`. It creates the schemas and registers the `default` namespace itself.
3. Redeploy `api`: it registers every active project's namespace at its start.
4. Leave the runners on: they register their versions again by themselves.
5. Wait for one [pass of the foreman](#then-wait-one-pass-of-the-foreman).

### Then wait one pass of the foreman

Each project has its own pass, about an hour after its last one started. Wait an hour and a quarter, and every project that is not quiet has had one (`foreman_pass_done` in the `foreman` service's log names the project). A quiet project gets its own when it wakes. Restarting `foreman` does not bring a pass forward, except for a project whose pass it cut.

The pass reconciles the two databases for its project, acting only on runs and workflows over 5 minutes old, and only on Temporal's definite *not found*.

- A run open in the database whose workflow Temporal no longer has is recorded `stopped` (reason `lost`, logged `run_lost`). Its task starts again, resumes its branch and reuses its PR.
- A planning run keeps its draft instead, which waits in Chats. A closed or dropped task is not started. A restart lost in turn holds its task (`fact:needs-human`) rather than starting again.
- An open workflow the database does not know (it was restored older than Temporal) is terminated (logged `workflow_orphan_terminated`), except a scheduled task's `fire_schedule`.

These heal by themselves: tasks and PR states, read again from GitHub; the scheduled tasks' Temporal Schedules, recreated by the pass; worker deployment versions, registered again by the workers.
