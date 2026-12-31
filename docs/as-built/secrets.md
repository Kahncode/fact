# Secrets

How fact keeps secrets out of what it stores, posts and pushes: who holds them, the scrubber, the places it runs, and the check before a push. How each credential is issued is in [runner credentials](runner-access.md).

Secrets are scrubbed where text is written, and nothing is scrubbed on read. Why: [Secrets are scrubbed where text is written](../adr/2026-12-03-secrets-are-scrubbed-where-text-is-written.md).

## Who holds which secret

| Holder | Secrets |
| --- | --- |
| API | The GitHub App key, the database password, the storage credentials, the service token, the session secret, the webhook secret, the Temporal JWT key, the Supabase secret key, the Resend API key. |
| Foreman | The GitHub App key, the database password, the service token. |
| Runner | Its pools' tokens, its harnesses' secrets and login files, and its scripts' secrets. It gets every GitHub and Temporal token it uses from the API, and the [tokens its chats read fact with](chat-access.md#a-chats-token). |

A runner refuses to start while its settings or environment hold the GitHub App key or the service token.

fact stores no harness credential. A workflow names one (`secret("NAME")`) and the runner fills it from its own environment. Why: [Secrets come from the runner](../adr/2026-12-03-secrets-come-from-the-runner-fact-stores-none.md).

On a person's machine the value comes from the pool's env file (`pools/<project>.<pool>.env` beside `fact.yaml`), else the runner's `.env`, else its process environment. They are read again at each use, so a changed secret needs no restart.

A GitHub runners job gets the project's Actions secrets as JSON in `FACT_SECRETS`, reads them once and removes the variable, so no subprocess inherits them.

A harness secret goes only to the command whose step names it, never into a Temporal payload. A `Script` step's `env` names secrets the same way, filled and scrubbed alike ([Script](workflows.md#script)). A runner serves a project whatever secrets it holds. A step whose harness or script names a secret the runner lacks ends a [runner configuration error](runner-pools.md#runner-configuration-errors), naming the secret and never a value, and its pool waits for a person. The runner's heartbeat says how each harness the machine runs signs in, `missing` included ([runners](runners.md)), which Settings shows on it; nothing is held for it.

A Codex login is a file and not a variable, so it goes further than the command that uses it. On `docker`, the folder that holds it is mounted in every container of a pool it signs in ([sandboxes](sandboxes.md#a-harnesss-login)), whichever harness the run uses, as a mount is fixed before the run chooses one. An agent there can read it. To keep it from a project, give the login to the other pools alone. The tokens the file holds as a session starts are scrubbed from what the step stores (`fact.worker.harness_logins`); one Codex gets by a refresh during the session is not known to the runner until the next.

A runner's heartbeat names the secrets its project's harness values reference that it lacks (`fact.worker.secrets.lacked_secrets`), never a value. A run that needs one goes to another pool, and a chat's choice no pool can run is off in the model picker, naming the secret ([Interactive sessions](interactive-sessions.md#choices)).

## The scrubber

`fact.core.secrets` finds secrets in a text and replaces each with `[scrubbed]`. A finding names the line and the rule or the held secret, never the value. It has two layers.

**betterleaks** finds what looks like a secret. fact runs the pinned binary once per call with its own configuration: the default rules plus fact's pool tokens, API tokens, run tokens and Claude Code's OAuth tokens.

The pin is a 2.x release because 1.10.1 crashed at start on Windows, in the WebAssembly runtime of its regex library (`createChildModule`). With 32 scans started at once on `windows-latest`, it crashed in 100 of 13,504 scans, and in 3,088 of 4,800 when its compiled library was not yet cached. 2.0.3 crashed in none of 9,888 scans, so a crashed scan is not retried: it refuses like any scan that cannot run. It costs more to start: about 0.3 s of CPU a scan on Linux, where 1.10.1 took 0.1 s, since it prepares every rule at each start.

A repository cannot change that scan: its configuration, ignore file and allow comments are not read, betterleaks' variables in the environment are dropped, and the working directory is an empty folder.

Findings are never checked with a vendor. betterleaks can send what it finds to the credential's provider (`-v`, `--validate`, `--analyze`, `BETTERLEAKS_VALIDATE`, `BETTERLEAKS_ANALYZE`): no command of fact's passes those flags, and a scan gets neither variable, or gets it as `false` before a push. The flags, the environment and the reading of the report are shared by every scan, in `fact.core.betterleaks_scan`.

**Held values** are the exact secrets the process holds, from its settings and what it was given since. Each is also looked for base64-encoded, percent-encoded and JSON-escaped, the longest first, and a key spanning several lines also line by line.

A value under 8 characters is skipped, since replacing it would mangle ordinary text.

A scan that cannot run, or whose report does not say it completed, raises an error, and what was about to be written is not.

A runner uses the held layer alone, with no subprocess, on each line a harness writes, on each line of a step's log and on the step's result, before it goes to Temporal. It looks for every value held then: the runner's, a [chat's token](chat-access.md#a-chats-token) included, and those the step's command was given. For a reply streamed in pieces it keeps back an end that could begin a secret, so one written across two pieces is still caught whole.

## Where it runs

### Files a runner uploads

The runner scrubs before it uploads, because it alone holds the run's secrets: its tokens, the harness credentials and the GitHub tokens it obtained, each until it expires.

A step's log and transcripts each have a scrubbed copy beside the original. Before each upload the copy catches up with whole lines only, in one scan; a partial line waits for its newline or the end of the step. A failed scan adds nothing and is tried again.

A copy on disk keeps the scan incremental: each byte is scanned once though the live upload sends the whole file each time, and the original stays on the runner for debugging.

Every other file a runner uploads, such as CI logs and saved sessions, is scrubbed whole. A chat's files are the exception when they are no text to scan: a picture other than an SVG, and a file that is not UTF-8, go up as they are ([files a reply shows](interactive-sessions.md#files-a-reply-shows)). The store does not scan a runner's upload again: it would not know the run's secrets.

The original on the runner's disk was not scanned by betterleaks, and a file a step downloaded is raw, so a step that reuses one scrubs it the same way first: a CI fix's job logs go into the workspace scrubbed, never as they are on disk ([CI and review](ci-and-review.md)).

### Files the factory writes

The store scrubs each text a factory process gives it, and leaves binary data alone. A file a person attached to a chat's message is the exception, kept as they sent it ([files a person attaches](interactive-sessions.md#files-a-person-attaches)).

### Database text

The API's sessions scrub, before each flush, every column that holds what agents and people wrote: step inputs and outputs, the conversation, notifications, instructions, task text, reasons and notes. All the strings of one flush share one scan.

A person's text is stored scrubbed, never refused. One that outgrows its column once scrubbed is cut to fit, so the request still succeeds.

Every text and JSON column is listed as scrubbed (`api/src/fact/api/scrubbed_columns.py`) or exempt with its reason (`exempt_columns.py` beside it), and a test fails on a column in neither. A bulk `UPDATE` bypasses the hook, so none may set a scrubbed column.

### Posts to GitHub

The GitHub client scrubs every string of a write's JSON body before it sends it, adding its own token to the held values. It is the one place every poster goes through, so none can forget, and a comment cannot be scrubbed once it is posted.

Reads are sent as they are. A GraphQL request counts as a write only when it is a mutation, and then only its variables are scanned: the query is fact's own text, and scanning it would cost a scan on every read of the task sync.

What was scrubbed is collected from the context of the running step, so an activity that records a step has nothing to return. `update_change_set` records none, since it is part of the step that described the change: it returns the warning, and the workflow puts it on that step ([change sets](change-sets.md#described-again-once-ci-is-green)). The step gets a warning on its outputs and the project one `secret_scrubbed` notification, saying where, what matched, and to rotate a real one.

The notification quotes the lines a secret was replaced on, taken from the scrubbed text alone, so a person can tell an example from a real secret after a later step rewrote the post. It records the step (`notifications.step_id`), which its run link opens.

The notification is an error when a held secret matched and a warning for a rule's finding alone. One is sent per run and step, however often the activity is retried. Posts that belong to no step, such as a task's status comment, send only the notification.

### Logs and error reports

Error reports pass the held layer, over what the process holds and was given. The request log masks by name instead ([observability](observability.md)).

A GitHub runners job keeps commands' output out of the public Actions log, which shows the run id, step names, outcomes and exit codes ([GitHub runners](github-runners.md)).

## The check before a push

Commits cannot be scrubbed, so what a push would send is checked first, over the commits the remote does not have yet.

A held secret in an added line or in a commit message refuses the push. The step fails naming each commit, file and line and the secret's name, nothing is pushed, and the commits stay in the clone.

A betterleaks finding alone is pushed with a warning and a `secret_scrubbed` notification, since a rule's finding may be a false positive.

In a merge commit the held secrets are looked for only in lines new to every parent: what a parent brought is read in that parent's own commits. betterleaks leaves merge commits out ([pushes](pushes.md#the-secret-check)).

A check that cannot run fails the push: nothing is pushed unchecked. The rest of a push is in [pushes](pushes.md).

## The betterleaks binary

`core/src/fact/core/betterleaks.py` pins the version and the checksum of each release file in one place. It downloads through the shared downloader, `fact.core.release_download` (retried, checked against the SHA-256), which the images copy beside it at build.

The hosted images and fact's sandbox image carry the binary under `/opt/fact/tools`, installed at build.

Tools are installed ahead, never at runtime. A download at the moment of a scan would make a write or a push fail for a network reason unrelated to the run, and would fetch an executable on every host.

One exception is left: where no preinstalled copy exists, fact downloads the pinned release once into `<data_dir>/tools/`, checking its SHA-256 before extracting it.

In a sandbox, the push check uses a Linux binary from a Docker volume mounted read-only, filled once per version.

Tests never download it: they use the copy `scripts/install_tools.py` installed in `~/.fact/tools/` (run by `scripts/setup.py` and CI's install step), or the image's, and fail without one.
