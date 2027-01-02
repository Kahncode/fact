# The API and its tokens

Everything the factory's UI does goes through its HTTP API, which a program can call as a person with an API token of
theirs. Below, `<factory>` is the factory's address: the scheme and host of this page when it came from a factory
(`https://app.sofact.dev` for the hosted one).

## The token

In a chat of fact, your instructions name a curl config file that holds your token: use that file, and leave out the
rest
of this section.

The token is read from the environment variable `FACT_API_TOKEN`. Check that it is set without printing it. When it is
not, ask the person to make one, and give them these steps:

1. Open `<factory>/account/api-tokens` (**API tokens** in the user menu) and press **Create token**.
2. Name it after its use. Choose **Read** if you only need to read. Choose **Read and write** if you must change
   something, such as answering a gate. Leave **Admin** off unless a route you need says admin below.
3. Pick when it expires and create it. The token shows once.
4. Set it as `FACT_API_TOKEN` in the environment you run in, such as in the shell that starts you, and start you
   again from there.

Never ask the person to paste the token in the conversation. Never write it into a file git tracks, a command line you
show, a log, an issue or a pull request. The person revokes it on the same page.

A token acts as its person and does no more than they can. A factory run with `fact dev` has no accounts, so its page
makes no token.

## Calling it

Send the token as a Bearer token:

```sh
curl --fail-with-body -H "Authorization: Bearer $FACT_API_TOKEN" "<factory>/api/v1/projects"
```

- 401: the token is missing, revoked or expired.
- 403: the token or its person may not do this, such as a write with a Read token.
- 404: there is no such thing, or the person may not see it.
- 409: the state does not allow it now, such as a gate already answered. The body says why.

A task key goes into a path or a query URL-encoded (`gh%3Aacme%2Fapp%2312`). A list that pages takes `limit` and
`offset`.

What each route takes and returns is in the OpenAPI schema of the factory's own commit, `factory_sha` in the JSON of
`GET <factory>/api/v1/version`:
`https://raw.githubusercontent.com/Kahncode/fact/<factory_sha>/api/openapi.json`.

## In a chat of fact

Your chat's token acts as the person whose message you answer, on the chat's own project. fact asks them first, in the
chat and in its own words, for whatever needs it:

| What you do | It asks |
| --- | --- |
| Read | Never, on the chat's project |
| Use another project of theirs, a read included | The first time in the chat |
| A write that is easy to undo: labels, Mark planned, reading again from GitHub | The first time in the chat |
| Any other write | Every time, unless they turned on **Allow all actions** |
| A write whose right is *admin* below | Every time |
| Start a run, once the chat started 10 | Every time |

A call that must ask does nothing and answers 428:

```json
{"detail": {"needs_person": "<request_id>", "wait": "/api/v1/runs/<run_id>/chat/requests/<request_id>/answer", "say": "..."}}
```

1. `GET <factory><wait>` waits for the answer, up to 50 seconds a call. Call it again while `state` is `open` and
   `waits` is true.
2. `allowed`: make the very same call again. It goes through once, and any change to it asks again.
3. `denied`: go on without it.
4. `open` with `waits` false, after 10 minutes: end your turn. The request stays, and its answer starts your next one.

403 is what no chat does: make a token, answer a request, turn on Allow all actions, write in or commit the chat
itself, or answer the gate it is about. The factory's own controls are never a chat's either.

## Answering a gate

`GET <factory>/api/v1/runs/<run_id>/status` gives the open gate: `gate`, with its `gate_id`, or null for none. Answer it
with a Read and write token, only with what
the person decided, as the answer is recorded as theirs:

```sh
curl --fail-with-body -X POST -H "Authorization: Bearer $FACT_API_TOKEN" -H "Content-Type: application/json" \
  -d '{"decision": "approve", "note": "Go with the second option."}' \
  "<factory>/api/v1/runs/<run_id>/gates/<gate_id>"
```

`decision` is `approve` or `reject`. The note is what the run's next agent reads.

## The routes

The routes about projects and runs that a token can call, with the right each needs: *read* is any token of a person
who sees the project, *write* a Read and write token of a member, *admin* one with **Admin** too, of an admin of the
project.

| Route | Right | Does |
| --- | --- | --- |
| `GET /api/v1/chat-count` | read | Count the chats that are the person's turn in every project their pages list. |
| `GET /api/v1/chat-history` | read | List the chats that ended in every project the person's pages list, newest ended first. |
| `GET /api/v1/chats` | read | List the unsettled chats of every project the person's pages list, newest message first. |
| `GET /api/v1/inbox` | read | List a page of the inbox across projects, one row per task, with how many open rows each filter has. |
| `GET /api/v1/needs-you-counts` | read | How many tasks need the person in each project their pages list; a project where none does is left out. |
| `GET /api/v1/notifications` | read | Newest first, a page of at most `limit` after skipping `offset`; by default the inbox: the unresolved ones. |
| `GET /api/v1/notifications/{notification_id}` | read | One notification, whatever its filter: what a link to an inbox item (`?item=<id>`) opens. |
| `POST /api/v1/notifications/{notification_id}/read` | write | Mark a notification read; reading it again keeps the first time. Reading one that only informs resolves it. |
| `GET /api/v1/pools/{project}` | admin | List Project Pools |
| `DELETE /api/v1/pools/{project}/{pool}/tokens/{token_id}` | admin | Revoke Pool Token |
| `PATCH /api/v1/pools/{project}/{pool}/tokens/{token_id}` | admin | Rename Pool Token |
| `GET /api/v1/problems-to-fix` | read | Home's row of each project with a problem a person must fix: the most severe, and how many more the project has. |
| `GET /api/v1/project-activity` | read | Each project's runs going, tasks next up, change sets merged on each of the last 7 UTC days, failures, cost. |
| `GET /api/v1/projects` | read | List Projects |
| `DELETE /api/v1/projects/{project}` | admin | Delete the project and everything fact holds of it at once; its files and namespace go after, best effort. |
| `GET /api/v1/projects/{project}` | read | Get Project |
| `GET /api/v1/projects/{project}/benchmarks` | read | Return the project's benchmark tasks, oldest first, each with where it stands and its newest points. |
| `POST /api/v1/projects/{project}/benchmarks` | write | Add a benchmark task: a copy of a task of the project, or written by hand. |
| `GET /api/v1/projects/{project}/benchmarks/fill` | read | Return how far the project's fill still going is; null without one. |
| `POST /api/v1/projects/{project}/benchmarks/run` | write | Fill the current key's point of one benchmark task, or of every one; a full point is never run again. |
| `POST /api/v1/projects/{project}/budget/lift` | admin | Lift the daily budget's hold for the rest of the UTC day: its held runs and tasks go on, after the response. |
| `POST /api/v1/projects/{project}/catch-up` | write | Read a quiet project again from GitHub after the response, at most once every few minutes. |
| `GET /api/v1/projects/{project}/chat-about` | read | Name what a new chat opened over a page is about, before its first message; 404 when the project has no such thing. |
| `GET /api/v1/projects/{project}/chat-choices` | read | Return a new chat's choices: its project's chat workflow's step, the default picked; none without one. |
| `GET /api/v1/projects/{project}/chat-count` | read | Count the project's chats that are the person's turn: those its list gives as `your_turn`. |
| `GET /api/v1/projects/{project}/chat-history` | read | List the project's chats that ended, newest ended first. |
| `POST /api/v1/projects/{project}/chat/files` | write | Keep a file for a message its sender has not sent yet: at most 20 MB (413), deleted after a day unsent. |
| `DELETE /api/v1/projects/{project}/chat/files/{file_id}` | write | Drop a file its person takes back before sending it; 404 for any other's, and one already sent. |
| `POST /api/v1/projects/{project}/chat/prepare` | write | Prepare the person's session of a new chat, or of the one on `task_key`. |
| `GET /api/v1/projects/{project}/chats` | read | List the project's unsettled chats, newest message first. |
| `GET /api/v1/projects/{project}/commands` | read | Return the last commands reported for the project's home repository: `harness`'s, else the latest. |
| `GET /api/v1/projects/{project}/comparison-preview` | read | Say how many runs the comparison would make, how many are done already, how many are left and what they cost. |
| `GET /api/v1/projects/{project}/comparisons` | read | Return the project's comparisons, or an experiment's, newest first: a page of `limit` after `offset`. |
| `POST /api/v1/projects/{project}/comparisons` | write | Start a comparison: only the runs it misses are run, and one that misses none is finished at once. |
| `GET /api/v1/projects/{project}/comparisons/{comparison_id}` | read | Return one comparison with what each setup measured against the reference, over every task and per task. |
| `POST /api/v1/projects/{project}/comparisons/{comparison_id}/analyze` | write | Have an agent report on a comparison that ended, once its runs ended and were scored; 409 while one is going. |
| `GET /api/v1/projects/{project}/comparisons/{comparison_id}/runs` | read | Return the comparison's runs, newest first: a page of at most `limit` after `offset`. |
| `POST /api/v1/projects/{project}/comparisons/{comparison_id}/stop` | write | Stop the comparison: nothing more starts, its runs in progress are stopped, those that ended stay. |
| `GET /api/v1/projects/{project}/experiments` | read | List the project's experiments, declared ones first in config order, then ended ones by name. |
| `GET /api/v1/projects/{project}/experiments/{name}` | read | Read one experiment, with its exposed runs, its forced runs and every report. |
| `POST /api/v1/projects/{project}/experiments/{name}/analyze` | write | Have the experiment's scorers score the ended runs they never did, then analyse it; 409 while one is going. |
| `POST /api/v1/projects/{project}/experiments/{name}/runs` | write | Start a live run of the variant on the task; the start's refusals are `POST /runs`'s. |
| `POST /api/v1/projects/{project}/github/check` | admin | Mint a token for the home and each confirmed repository of the project; say what the App reached (never the token). |
| `GET /api/v1/projects/{project}/improve-counts` | read | Count what each view of the project's Improve tab lists. |
| `GET /api/v1/projects/{project}/inbox` | read | List a page of one project's inbox, one row per task, with how many open rows each filter has. |
| `GET /api/v1/projects/{project}/insights` | read | Count the project's runs created in [`from`, `to`): per day by outcome, tasks done, cost, human share and per stage. |
| `POST /api/v1/projects/{project}/labels/sync` | admin | Create fact's labels on the project's task repository (409 when its tasks are not GitHub issues). |
| `GET /api/v1/projects/{project}/notifications/{notification_id}` | read | One item of the project's Inbox, whatever its filter; another project's is not found. |
| `GET /api/v1/projects/{project}/onboarding` | read | Return whether the project is onboarding, what is wrong with its home's `.fact/`, and its prompt's facts. |
| `POST /api/v1/projects/{project}/onboarding/check` | write | Read the home's `.fact/project.yaml` again and make the project live if it reads now (Check again). |
| `POST /api/v1/projects/{project}/pause` | admin | Start nothing in the project by itself; runs already going continue, and Run now still starts. |
| `POST /api/v1/projects/{project}/planning-sessions` | write | Start a chat (New chat, New task): its task, its run and the person's first message. |
| `GET /api/v1/projects/{project}/problems` | write | List what stops or weakens the project now, ordered: errors, warnings, info, then the cases' order. |
| `POST /api/v1/projects/{project}/repositories/{owner}/{name}/confirm` | admin | Record the viewer as having confirmed the repository, once GitHub says they are `admin` on it; else 403. |
| `GET /api/v1/projects/{project}/repository-confirmations` | admin | List the repositories waiting for an admin of them to confirm them, and whether the viewer may; reads GitHub. |
| `GET /api/v1/projects/{project}/repository-setup` | admin | Each repository's setup checklist, advice only; reads GitHub, writes nothing. |
| `GET /api/v1/projects/{project}/results-chat` | read | Read the subject's open chat (`subject`, `name`: `key` null when it has none), or the chat of task `key`. |
| `POST /api/v1/projects/{project}/resume` | admin | Let fact start the project's work again, its missed scheduled tasks too, filling its pools after the response. |
| `GET /api/v1/projects/{project}/runs` | read | Return the project's runs as `GET /runs?project=` does: the Runs page and Home of one project. |
| `GET /api/v1/projects/{project}/scorers` | read | List the project's scorers still defined, by name. |
| `GET /api/v1/projects/{project}/scorers/{name}` | read | Return one of the project's scorers, with what the list gives for it. |
| `GET /api/v1/projects/{project}/scorers/{name}/runs` | read | Return the runs that have the scorer's `score`, each once by its latest value: a page of `limit` after `offset`. |
| `POST /api/v1/projects/{project}/scorers/{name}/score` | write | Have the scorer score the runs that ended in the range and its version has not scored; 404 for no such scorer. |
| `GET /api/v1/projects/{project}/scorers/{name}/weeks` | read | Return each week of the last 90 days, oldest first, with its live runs' median, lowest and highest `score`. |
| `POST /api/v1/projects/{project}/task-comparison` | admin | Compare the project's open tasks at GitHub with the mirror's at the next sync pass, correcting what differs. |
| `GET /api/v1/projects/{project}/task-labels` | read | List every label the project's tasks carry, open and closed ones, sorted. |
| `GET /api/v1/projects/{project}/task-queue` | read | Count the tasks of each group of the project's queue, and say what holds the whole project. |
| `GET /api/v1/projects/{project}/tasks` | read | List a page of the project's tasks from the task mirror, each with its place in the queue and its latest run. |
| `GET /api/v1/projects/{project}/tracker` | read | Link the project's task tracker: its list of tasks and its own search for the Tasks page's text and filters. |
| `PUT /api/v1/projects/{project}/visibility` | admin | Make the project public (409 while any repository is not public on GitHub now, or it is internal) or private. |
| `GET /api/v1/projects/{project}/workflows` | read | List the project's workflows; read from GitHub at most once per `WORKFLOWS_TTL` (a checkout each time). |
| `GET /api/v1/projects/{project}/workflows/{workflow_type}/insights` | read | One workflow type's numbers over the window's runs: headline, time per day, stages, versions and manifest. |
| `GET /api/v1/runs` | read | Active runs first (any status but `finished`), then the newest: a page of at most `limit` after `offset`. |
| `POST /api/v1/runs` | write | Start the task's workflow; the new run gets the handoff note its last run left (`RunInput.handoff_run_id`). |
| `GET /api/v1/runs/{run_id}` | read | Return the run page's run: the run, its manifest, its steps in order, its handoff note, its task, its PRs and its links. |
| `PUT /api/v1/runs/{run_id}/chat/allow-all` | write | Turn the person's Allow all actions in this chat on or off: admin actions and another project still ask. |
| `GET /api/v1/runs/{run_id}/chat/choices` | read | Return an open or paused chat's choices, with the pick it runs on; another harness's are off once started. |
| `POST /api/v1/runs/{run_id}/chat/read` | write | Mark the chat of the run's task read by this person; the service, which is no person, marks nothing. |
| `GET /api/v1/runs/{run_id}/chat/requests` | read | List what the chat's agent asks its person to allow, oldest first, and what it did or was denied. |
| `POST /api/v1/runs/{run_id}/chat/requests/{request_id}` | write | Allow or deny what the chat's agent asked: its person alone, once (409 when answered already). |
| `GET /api/v1/runs/{run_id}/chat/requests/{request_id}/answer` | read | Wait for the person's answer to a request of the chat's agent, up to `wait` seconds and 10 minutes in all. |
| `GET /api/v1/runs/{run_id}/conversation` | read | Read the run's task's conversation, across all its runs, oldest first: whole, or what the reader does not have. |
| `POST /api/v1/runs/{run_id}/ending/change` | write | Have the agent go on with the proposed ending that changes `.fact/`, in the same chat (module docstring). |
| `POST /api/v1/runs/{run_id}/ending/start` | write | Start the runs the proposed ending names, exactly `runs` of them, and end the chat (module docstring). |
| `POST /api/v1/runs/{run_id}/gates/{gate_id}` | write | Answer an open gate, of a run going or one that failed; 409, saying why, when that gate is not open. |
| `GET /api/v1/runs/{run_id}/gates/{gate_id}/chat` | read | Read the gate's chat: its task, project and last run (none before Chat opened it), and its gate. |
| `POST /api/v1/runs/{run_id}/instructions` | write | Send instructions to the run: its running agent session takes them where it can, else its next one. |
| `GET /api/v1/runs/{run_id}/messages/{key}/files/{file_id}` | read | Read one file of a message, for whoever may read its conversation: a picture, a text or an agent's page inline. |
| `GET /api/v1/runs/{run_id}/moves` | read | Every move a run of this run's workflow version ever made: what its graph draws beside its declarations. |
| `GET /api/v1/runs/{run_id}/scores` | read | Read the run's scores, by name then scorer. |
| `GET /api/v1/runs/{run_id}/session` | read | Read the interactive step's state (thinking, applying, waiting for you), last reply and output; 409 if none. |
| `POST /api/v1/runs/{run_id}/session/apply` | write | Apply the session's current output (the workflow's apply callable); 409 when there is none to apply. |
| `POST /api/v1/runs/{run_id}/session/cancel` | write | Drop the message queued behind the running turn: it never runs. 409 when none is queued. |
| `POST /api/v1/runs/{run_id}/session/commit` | write | Commit a planning session's plan: land its spec, write its tasks, end the run (`planning-sessions.md`, Proposal and commit). |
| `POST /api/v1/runs/{run_id}/session/finish` | write | End the interactive step: it returns its last output and the run goes on. |
| `POST /api/v1/runs/{run_id}/session/messages` | write | Send the agent a message; while a turn runs it is queued as the next one's (`queued`, one at most: `replaced`). |
| `PUT /api/v1/runs/{run_id}/session/output` | write | Replace the step's current output with the person's edit (a card edited in the planning view). |
| `POST /api/v1/runs/{run_id}/session/pause` | write | Pause the session: a planning session's run ends `stopped` at once, keeping its draft (a message resumes it). |
| `GET /api/v1/runs/{run_id}/stages/{stage_id}/attempts/{attempt}/output/{name}/stream` | read | Stream a step attempt's output text from byte `offset` (an EventSource's `Last-Event-ID` wins), then each chunk. |
| `GET /api/v1/runs/{run_id}/status` | read | Query the workflow's own view: current stage and attempt, the open gate, why it waits, outcomes so far. |
| `POST /api/v1/runs/{run_id}/stop` | write | Cancel the run's workflow with a reason; it ends `stopped`, leaving a handoff note, its branch and its PRs. |
| `GET /api/v1/search` | read | Find projects, tasks and runs; nothing for no text. |
