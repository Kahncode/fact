# History is never unlinked or deleted

Deleting a cached task once set the reference of its runs to NULL first. A one-second network failure then made the sync drop about 165 tasks, and 172 runs silently lost their link, which nothing could rebuild. Runs, steps, outputs, messages, notifications and audit rows are history: a foreign key that refuses a delete means the row is used, so it stays, closed. No `SET NULL`, no deleted dependents, no swallowed constraint error. Only deleting a whole project removes history.

## Consequences

Closed cache rows that runs reference pile up, on purpose.
