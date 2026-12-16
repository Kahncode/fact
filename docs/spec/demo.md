# The demo

`demo.sofact.dev`, where the landing page's "See it for yourself" goes: fact's own UI on a *demo snapshot*, a static copy of the project `fact` at one moment, read only, with no account. This page says what the snapshot holds and how it is kept safe. Making and deploying one is in [Deploy the demo](../guides/deploy-demo.md).

The demo stands in for the public instance while the factory that builds fact runs on a person's machine. Once that work runs on the hosted factory and the project is public there, the link moves to it and the demo goes away.

Why a snapshot and not sample data: the repository behind it is real and public, so every issue and pull request it links to opens, and "fact builds itself" is what the visitor sees.

The seeded factory is a different thing: it has no real repository behind its links, holds test data, and is for reviewing the UI's states.

## Making one

`scripts/demo_snapshot.py` runs on the factory's machine and writes a bundle, a SQLite database and an artifact folder, which is never in git.

It works on a copy taken through a read-only connection and never writes to the factory's `data_dir`, so the factory keeps running.

## What it keeps

The project `fact` alone:

- its runs, steps, outputs, conversations, notifications and tasks;
- what its Improve tab reads: benchmark tasks, their runs and points, exposures, scores and scorers, each dropped with a run left out;
- its runs' logs and transcripts.

Users, sessions, tokens, the audit log, webhook deliveries, runner and pool rows and the factory project are left out.

A table is kept because it is listed, so a new table is left out until someone lists it.

## One moment

The snapshot is the project as it was at a given time, an option of the script. A good moment has runs going, some waiting on a person, and a long queue.

Whatever started later is cut. A run, step or notification still open then is open again.

Old task labels were not recorded, so the queue is rebuilt: a task whose first run started after the moment is ready.

## Edited, and said so

An edits file in the repository lists the runs left out, and the runs staged to show a state the moment lacks.

Runs are left out only for mishaps that say nothing about a real project: fact breaking because fact was changing it, a Claude limit or an outage. An ordinary failure stays.

Days on which no run was going are removed by moving everything before them forward, so the charts have no gaps. What else happened on such a day, such as a task filed, moves to the next day kept.

A merge older than the record of how a change set merged is recorded as auto merged when no one acted on its run, by the rule Insights' "No human action" uses. Insights would otherwise count it as a human review.

## Scrubbed twice

The first pass runs while copying, over every text column and file. It removes secrets, by the [rules fact already applies](secrets.md), and the machine's paths, user name and emails. A file betterleaks finds something in is left out whole.

The finished bundle is then scanned again from scratch, and any finding means no bundle.

The script reports what it removed, and a person looks at the result in a local preview before it is uploaded: what was published cannot be recalled.

## A frozen clock

The server and the page both take the snapshot's moment as now, so "2 hours ago", a running step's time and "last 7 days" never age.

A snapshot is replaced only when someone wants a better one. With the clock frozen, refreshing it on a schedule would add nothing.

## Read only, twice

The project is public and the visitor anonymous ([Access](access.md)), and the demo's server also refuses every method but GET and HEAD.

It holds no secret, calls neither GitHub nor Temporal, and has no sign-in: `/` and `/login` open the project.

A chat open at the moment still lists and opens. Its live state, which only Temporal knows, is left unread, and the chat shows its conversation and plan without it.

The banner replaces the public view's: "Demo: a static snapshot of fact building fact, edited to show every state. Read only.", with a link to `sofact.dev`.

## Hosting

The demo is one service in a Railway environment of its own, `demo`, of the `fact` project. The environment is made empty, never duplicated from `production`, since a duplicate copies its variables.

Railway isolates each environment's private network, so the demo cannot reach production's Temporal. A separate Railway project would isolate nothing more.

The bundle sits on the service's volume. The demo uses neither Supabase nor production's bucket, because it would then need credentials.

It is deployed by hand, code and snapshot together. It is not part of the infrastructure as code, which describes `production`.
