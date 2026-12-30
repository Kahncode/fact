# Artifacts and streams

Where logs, transcripts and other files are kept, how a runner writes them without a storage credential, how a step's output is followed live, and how open pages hear about changes.

Logs, transcripts and diffs stay out of Temporal payloads and the database: both carry artifact keys.

## The artifact store

The store is the local folder `<data_dir>/artifacts`, or an S3 bucket (Supabase Storage) when `artifact_store.s3` is set. Both sit behind one interface, `ArtifactStore`, in `core/src/fact/core/artifacts.py`.

A local write goes to a temporary file first and replaces the target, and a streamed S3 upload becomes visible only once it is whole, so a reader never sees half a file.

Keys are relative paths. An empty segment, one starting with a dot, an absolute path, a drive letter or a name Windows cannot hold is refused, on every system; the API answers 400.

### What is stored

| Key | File |
| --- | --- |
| `runs/<run>/<stage>/<attempt>/output.log` | The step's log. |
| `.../events.jsonl` | An agent step's transcript as fact's own events, the same for every harness. |
| `.../transcript.jsonl` | The harness's raw output, kept for debugging. |
| `.../prompt.md` | The prompt an agent step was given, rendered. |
| `.../input.json` | A Script step's input, only when it is over 64 KiB; a smaller one is in the step's row. |
| `.../changes.json` | What a writing step's commits changed, each file with its diff. |
| `runs/<run>/handoff.md` | The note a run leaves for the next run of its task. |
| `runs/<run>/chat/<file id>/<name>` | A picture or a page a chat's reply shows ([Files a reply shows](interactive-sessions.md#files-a-reply-shows)), or a file a person attached to a message. The name in an attached file's key is its ASCII form, which every store takes. |
| `chat-uploads/<file id>/<name>` | A file attached to a message not sent yet ([Files a person attaches](interactive-sessions.md#files-a-person-attaches)). |
| `runs/<run>/sessions/<session>.jsonl` | An agent session's file, saved while its run waits without a workspace. |

Steps attach other files beside these, such as CI logs.

### Compression

A runner compresses the final upload of each text file with gzip, after scrubbing it: logs, transcripts, prompts, inputs, changes, saved sessions and CI job logs. The key stays the same. Compression runs in a thread, off the event loop.

Why: these files are most of what the store holds, and they shrink 3 to 27 times, so the store grows more slowly and reading them back costs less egress.

What stays plain: live uploads, which replace the file each time, and what goes through the API's `PUT`, such as the handoff note, which is small and which a run of an older version may read. Files stored before compression stay as they are.

Every reader takes both, through `core/src/fact/core/text_artifacts.py`:

- A text artifact is known by its name's suffix (`.log`, `.jsonl`, `.json`, `.md`, `.txt`, `.patch`). It is compressed when its first two bytes are gzip's, which no UTF-8 text starts with. No storage header says it.
- Any other artifact is never compressed nor decompressed, even one that is a gzip file.
- Offsets and sizes count the text's bytes, never the stored ones.
- A reader that takes a compressed file in pieces fetches it once, keeps it compressed in memory while it reads, and decompresses each piece when it is sent.

`ArtifactStore.open`, `stat` and `read` give the stored bytes, and so does a presigned `GET`, on both stores: the runner's `download` decompresses. `GET /api/v1/artifacts/{key}` answers with the text.

### Retention

The hosted factory deletes a run's files 30 days after the run ended (`fact.api.sync.run_files`). The foreman does it [once a day](task-mirror.md#the-foreman), beside the projects' passes, so a slow store never delays a start.

Batch after batch, until none is left, it takes the runs that ended before the limit and are not marked, the oldest first and at most 200, deletes `runs/<run>/` of each, then sets `runs.files_deleted_at`. The files go before the mark, so one cut in between deletes again. A run whose delete failed is logged and stays unmarked for the next batch. S3 answers the objects it could not delete beside a 200, so `delete_prefix` raises on them. A run that has not ended is never due.

`handoff.md` stays while the task's next run would read it: the task is open, and the run is its latest that ended, or its latest that ended and was no planning run. The run is then marked `runs.handoff_kept`. Each batch asks the database which of those runs alone no longer need their note, because the task closed, a later run ended or the draft was settled, and deletes it.

A chat's files are under their run, so they go with it, and with a deleted project's runs. What reads the files goes on without them. Each message of the conversation says `files_deleted`, and its files show "File deleted". The run says `files_deleted_at`, and its steps show "Files deleted" in place of the transcript or the log, beside the tabs their row still fills. An output stream sends `end` at once. An experiment's or a comparison's analysis leaves the transcript out, and a planning session whose saved session is gone opens a new one.

The gate is the store, not a setting: a factory on the local store deletes no run's files by itself.

An upload no message sent is deleted after a day, on both stores (`fact.api.sync.chat_uploads`), by the same daily work, in batches of 200. A project's delete removes its own.

On a machine running `fact dev`, `fact cleanup` deletes the artifacts and step logs of every ended run, or only of those ended before `--older-than`. The rows stay, so cost history survives and a deleted file reads 404.

## Presigned URLs

Only the API holds the storage credentials. A runner asks `POST /api/v1/artifact-urls` for a URL that allows one method on one key of its own projects' runs, and sends the bytes straight there. Another project's run answers 403.

The URL is its own credential and lives `artifact_store.presign_seconds` (15 minutes). The request carries none of the API client's headers, so a pool token never reaches storage. It states its size up front, because S3 refuses a chunked body.

The local store presigns too: its URLs are the API's own `/api/v1/presigned/<key>`, signed with HMAC under the API's secret. A runner therefore makes the same calls everywhere and holds no storage credential locally either.

Outside dev, without `session_secret`, local URLs are signed with a key of the process and stop working when the API restarts.

A control activity's writes, such as the handoff note, go through `PUT /api/v1/artifacts/{key}`.

People read through `GET /api/v1/artifacts/{key}`, anonymous visitors too for a [public project](auth.md#public-projects)'s runs, which streams from S3 when hosted. Reading through the API avoids cross-origin access to the storage domain and keeps the response headers fact sets.

Artifacts are untrusted agent output: logs and transcripts are served as plain text and everything else as a download, never sniffed.

### Files of a chat

One route alone serves a run's files for the browser to draw: a message's file (`message_file` in `api/src/fact/api/routers/conversation.py`), never sniffed. It serves only what the message's record names: an agent's file as the media type recorded there, a person's as a picture or a download ([files a person attaches](interactive-sessions.md#files-a-person-attaches)).

Every response carries `FILE_POLICY`: `sandbox allow-scripts` without `allow-same-origin`, `default-src 'none'`, inline scripts and styles, and `data:` and `blob:` images and fonts. A page's scripts run, but it has no origin, no session and no network, in the conversation's frame or opened by its address.

The policy cannot stop a frame from navigating to another site, so the app's own `index.html` is served with `frame-src 'self'` (`api/src/fact/api/ui.py`).

## Live output

While a step runs, its runner uploads `output.log`, `transcript.jsonl` and `events.jsonl` again, whole, each time they grew. S3 has no append, and a whole file replaces what an earlier try of a retried activity left without any listing, ordering or reset.

The first upload goes at once, even empty, to clear that earlier try. Then a file that grew goes at the step's pace, and no sooner than its size at 512 KiB/s after the previous upload, so a long transcript costs no more bandwidth than a short one.

| The step | A file that grew goes |
| --- | --- |
| Nobody follows its output | at most every 5 minutes |
| A stream follows any of its outputs, or an interactive turn pushed its events | at most every minute |

Why two paces: every upload is a storage request, which the hosted store bills and logs, and most steps run with nobody watching.

After each live upload the runner calls `POST /api/v1/artifact-writes`, which stores nothing and wakes whoever is reading that file. On S3 the API never sees an upload, so without the call a reader would wait for the stream's slow look; sending the bytes through the API instead would put every transcript through it.

The call's answer, `followed`, says whether a stream follows the step, and sets the pace of the next uploads. A person who opens the output of a step already running waits at most one slow upload for the fast pace.

Why the open streams themselves are the signal: nothing is stored or has to expire, and an answer that is wrong costs only speed. An API process knows its own streams alone, so with several of them, or when the call fails, a step goes at the slow pace and its readers at the slow look.

A live upload uses the same presigned URL for a minute before it asks for another.

Live uploads are best effort: one that failed is tried again at the next tick. The upload at the step's end is the final one, compressed, and no live upload can land after it. It is told to the API too, since a transcript's goes before the step has ended.

A GitHub job's own log goes through the same uploads every 5 s and is told to nobody: no stream follows it. Its last upload, at the job's end, is compressed.

An interactive turn is faster, because a person is reading it. Its runner reads the agent's events every 100 ms instead of every 2 s and uploads them after each read that added lines.

What is uploaded is a scrubbed copy ([secrets](secrets.md)); the files the agent and the commands wrote stay on the runner's disk.

Steps never depend on the API being up: a report that still fails after its retries is logged and dropped, and the step's log stays on disk.

## Following a step's output

`GET /api/v1/runs/{run}/stages/{stage}/attempts/{attempt}/output/{log|transcript|raw_transcript}/stream?offset=N` sends the file from a byte offset, then what is added to it. It is the one path the UI reads output through.

| Event | Meaning |
| --- | --- |
| `output` | A piece of text and the offset to resume from. The offset is also the event's id, so a reconnecting browser resumes by itself. |
| `reset` | The file was emptied for a retried attempt: start again at 0. |
| `end` | The step has ended and the whole file was sent. The client closes the stream, or the browser would reconnect. |

The stream reads the step's status before the file. A step ends after its final upload, so once it reads `finished` the file it reads next is complete.

It reads the attempt's own key, never the reference stored on the row, and keeps characters whole across pieces.

On the local store every write goes through the API and wakes the stream, so it does not poll.

On S3 a stream reads the store only when woken, by a runner's notice of an upload or a commit of the step. It also looks every 30 s, for an upload whose notice was lost. A look asks the file's size and version (its ETag), so a file that did not change costs one request. One that did is read only from the bytes the stream does not have yet, never past its end, which S3 answers with an error.

A stream already past the start first reads the file's first two bytes, which say whether the compressed final version replaced the live file. If so it fetches that version whole, once, and goes on from its offset in the text, with no `reset`. Only a final version whose text is shorter than what was sent resets the stream, as an agent step's `events.jsonl` can, written again [without its deltas](harnesses.md). Each read checks the version it came from: when the file was replaced between two reads, the stream stops there and the next look goes on from the same offset.

Why so slow: every look is a storage request and a log line of the hosted store, for as long as a tab stays open.

A visitor of a public project gets the same stored bytes as a member: nothing is scrubbed on read, because the runner scrubbed before uploading.

## Change hints

`GET /api/v1/stream?topic=...` tells open pages that something changed. Each event names a run, step, notification, project or task, with its project and run, and carries no data: the page reads it again through the route it already uses.

Hints rather than payloads keep one source of truth, and a lost hint costs one refetch. There are no event ids and no replay: a client that reconnects reads again what it shows.

| Topic | What it carries |
| --- | --- |
| `project:<name>` | Everything of that project. |
| `run:<id>` | That run and its steps. |
| `home` | Every hint, for the pages showing several projects. |
| `notifications` | Notifications only, for the badge every page has. |

No topic, or an unknown one, is refused (400). A project's page, a run's included, subscribes to its project plus `notifications`, so it does not receive every project's hints. How a page turns hints into reads is in [the web app](web-app.md#live-updates).

A person hears only of the projects listed for them and the public ones they follow; a factory admin also gets hints about no project. A project or run they may not read is 404, and one they can read that is neither listed for them nor public is 403.

Without signing in, a visitor follows exactly one public project. The stream ends at the next hint once the project stops being public, and `api.anonymous_stream_limit` (100) caps how many are open (429 past it).

A subscriber 1000 hints behind is ended, so it reconnects and reads again. Both streams send a ping every 15 seconds to keep proxies from closing them.

### How hints are made

The API's session class collects the runs, steps, notifications, projects and mirrored tasks a transaction changed, and publishes them in the process after the commit. Hooking the session rather than each route means a new write path cannot forget, and a rolled-back write says nothing.

SQLAlchemy runs the `after_commit` hook when a savepoint is released too, so `session.begin_nested()` publishes the hints collected so far before the transaction commits: a page may then read the rows as they were. The routes that record a message and a notification therefore insert with a plain `flush` and roll back the whole transaction when another request took the key.

A task's hint (`fact.api.task_hints`, its `id` the task's key) is sent only when a column a list or its page shows changed. A sync that stamps a row it found unchanged says nothing.

A bulk `UPDATE` bypasses that tracking, so its caller names the rows with `events.changed`. So does a write to a table no hint tracks that changes what a page shows, with its run's hint: a message recorded in a conversation, a draft discarded, a score saved. The UI polls none of these.

The foreman is another process. Its sessions use a `Forwarder`, which posts each commit's changes to `POST /api/v1/stream/events` for the API to publish. A failed post is logged and dropped.

Subscriptions live in the memory of the one API process. A restart loses only connections that reconnect anyway.
