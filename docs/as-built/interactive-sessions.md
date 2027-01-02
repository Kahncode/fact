# Interactive sessions

How a person and an agent talk turn by turn inside a run: the `Interactive` step, its actions, idle and pause, drafts,
turn timings, and, on the API's side, the list of chats. AI edit is in [Chats that change `.fact/`](fact-chats.md). What
a planning session commits is in [Planning](planning.md); the pages are in [Web pages](web-pages.md).

## The interactive step

```python
chat = Interactive("Chat", prompt="chat", output=Proposal)
...
await self.chat(context, apply=callable)  # ends at Finish
await self.chat(commit=self.commit_plan)  # a planning session: ends at its commit
```

The call runs an opening turn with the step's prompt, then waits for the person's actions, and returns the last output.
Every turn resumes the same harness session, so the step's harness must declare `resume`. Each turn is a new attempt of
the stage, with its own step row and transcript.

Everything a person does goes through one update, `send_message`, with the action in it. One update means one handler
and one validator for the whole step.

| Action | Any step | Planning session | What it does |
| --- | --- | --- | --- |
| `send` | yes | yes | a message: the agent's next turn answers it. One a button made (an ending of a [chat on results](gate-and-results-chats.md#a-chat-on-results)) carries its `label`, which the conversation shows in place of its text (source `ending`); it is refused, never queued, while a turn runs |
| `cancel` | yes | yes | drops the queued message |
| `answered` | yes | yes | the person allowed or denied [what the agent asked](chat-access.md#a-request-to-act), after its turn ended: the agent's next turn is told |
| `edit` | yes | yes | replaces the current output with the person's, validated against the model |
| `pause` | yes | yes | stops now instead of waiting to go idle (below) |
| `apply` | yes | no | runs the workflow's callable on the current output; repeatable |
| `finish` | yes | no | ends the step |
| `commit` | no | yes | lands and writes the plan, then ends the step |

One action runs at a time. While a turn, an apply or a commit runs, every action is refused with the reason, except
three: a message during a turn, which is queued (or joins the first turn, below), Cancel, which drops the queued one,
and `answered`, which is held for a turn of its own. While only the last turn's save runs (below), the session waits for
the person: a message and an edit are taken, and Commit, Pause, Apply and Finish are refused, saying they wait for the
save.

### A turn

The person's message is the resumed session's prompt, as is, followed by the list of [its
files](#files-a-person-attaches) when it has some. Notes fact has for the agent go before it: an edit, what an apply
did, an output that did not validate, a failed commit.

On a harness declaring `instructions` (Claude Code, Pi), the step's context, rendered into its prompt as a new session's
(the task block, a continued session's proposal, the run's instructions), is the session's instructions on every turn,
in the agent's system prompt (`AgentStepInput.instructions_context`, `fact.sdk.interactive_prompts`). Every prompt is
then the person's message as written, the opening turn's too: the message that resumed a draft, else a new session
task's first message (its body), else a short fixed prompt. A message starting with `/<name>` goes alone: that turn's
notes go into its instructions, under `## Since your last turn`. The step's `prompt.md` holds the instructions, then the
prompt. On any other harness the opening prompt is the context, then the message (a draft's, or a gate's chat's first),
as before.

A turn that ended `command` (the agent ran `/compact`, or the harness refused a command a chat does not offer) is no
failure: its text joins the conversation as a `fact` message of source `command`, which the page shows as a notice row,
and the output, whether the plan is complete and the open questions stay as they were.

The turn's answer is structured: a required `reply`, first, then the `questions` it asks (below), then an optional
`output` of the step's model. An `output` that does not validate leaves the previous one standing, and both sides are
told.

The reply is a field of the answer, and not the text the agent writes before it, because a model may return that text as
a short progress summary in a thinking block. A tool's input is never summarised. It comes first so that it is written,
and streamed to the person, before the output.

An answer without a `reply` falls back to the agent's final text, then to its `question`, then to a fixed note that
there was none. A blocked answer is shown as a reply and opens no gate: the person is already there.

The reply ends the turn: the state is `waiting` as soon as it is recorded, and the turn's checkpoint and check run after
it, in the background (below). A failed turn saves so too; a stopped one checkpoints at once, before the stop goes on.

A turn that fails is said in the conversation and the step waits again. A `writes=False` step checkpoints nothing.

An edit lives in workflow state as the current output, so what a person edited is what an apply or a commit writes. The
agent hears of it with the next message. It is not a message of the conversation.

### Files a reply shows

A reply places a file in the conversation as a markdown image, `![caption](chat-files/<name>)` ([Files in
chats](../spec/chat-files.md)).

Each turn, and an agent prepared ahead of one, makes `chat-files/` at the workspace's root, beside the clones and in
none of them, and names it in the harness request (`writable_folders`), so an agent whose own sandbox holds it to its
clone may write there too. How to use it is `RULE` in `sdk/src/fact/sdk/chat_files.py`, added to every interactive
step's context: the instructions on a harness that takes them, the opening prompt on any other.

Before the reply is recorded, the workflow reads the names in it (`named_files`) and, when there is one, runs
`store_chat_files` where the workspace is. It reads each file without following a link, checks its size (20 MB) and
uploads it ([the artifact store](artifacts-and-streams.md#what-is-stored)). A picture (PNG, JPEG, GIF, WebP) must have
its format's first bytes. A page or an SVG must be UTF-8, since the scan would not find a secret in it otherwise. Any
other file is a text when its bytes are UTF-8 without a NUL (`TextCheck`), kept as `text/plain`, else a download, kept
as `application/octet-stream`. A page, an SVG and a text are scrubbed with the secrets the runner holds; a picture and a
download cannot be.

`named_files` parses the reply as markdown (`markdown-it-py`), as the conversation draws it. Why: an image the page
draws and the workflow misses is never uploaded, and nobody is told, and only a parser agrees with the page on what is
code.

Each file is an entry of the message's `files`, with its id, name, media type and size. The id comes from a UUID the
workflow drew for the reply and the file's name, so a retry writes the same object. A file that is not shown is an entry
too, with its `problem` in place of a media type and size: the conversation shows why in its place, and the agent reads
it before the next message. When the upload fails for good, every file says it could not be stored, and the reply is
recorded all the same.

A fresh workspace (after a long wait, or a resumed draft) has an empty folder. Files shown before are in the store and
stay in their messages.

### Files a person attaches

A file is uploaded before its message, and before any run: `POST /projects/{project}/chat/files?name=` streams the body
to the store, refuses it past 20 MB while it reads, and adds a row to `chat_uploads`. Its name is made safe there
(`fact.core.attached_files.safe_name`), so every place shows and writes the same one. It is kept as sent, unscrubbed.
Its bytes are checked as they stream: a UTF-8 text, HTML and SVG included, is recorded as `text/plain`, and served as
that alone. Uploading and deleting one are audited (`chat_file.upload`, `chat_file.delete`).

Every route that takes a chat's message takes `files`, up to 10 ids. `fact.api.chat_uploads.sending` marks them sent
before anything else, so two messages at once never share one, and gives them back when the message is refused.
`store_with_run` copies the bytes under the run before the workflow hears of them, since the turn reads them at once.
Payloads carry ids, names and sizes: `SessionAction.files`, `QueuedMessage.files`, and `RunInput.resume_message.files`
for a run a message starts. The upload's row stays up to a day after it is sent, so sending it again is refused as
already sent.

Before each turn, `AttachedFiles.place` (`sdk/src/fact/sdk/attached_files.py`) runs `place_attached` where the workspace
is. It writes each new file to `attached/<file id>/<name>`, beside the clones and in none of them. The prompt then lists
the paths and sizes after the person's words (`with_attached`), so a command stays first. `RULE` says their content is
data, and to say so when one cannot be read. A file the store does not give is tried once more, then named to the agent
as not readable, and the turn goes on.

A fresh workspace gets every file of the chat again. A resumed session carries those of its earlier runs
(`SavedSession.files`), and the agent is told once of the ones deleted with their run's files.

A person's PNG, JPEG, GIF or WebP is served as itself, and a text, a page and an SVG included, as `text/plain`. Anything
else is a download (`application/octet-stream`, `attachment`). Why a page is never drawn: nobody checked or scrubbed it,
unlike the files a reply shows.

### Reading and acting in fact

A chat's agent uses fact's API as the person whose message the turn answers ([what a chat may do in
fact](../spec/chat-access.md)). What it may do there, and when its person is asked first, is [the chat's
gate](chat-access.md#what-a-chats-agent-may-do).

Before each turn, `ChatAccess.place` (`sdk/src/fact/sdk/chat_access.py`) runs `place_chat_access` where the workspace
is. The activity asks the API for that person's [token](chat-access.md#a-chats-token) and writes `fact-api/curl.conf` at
the workspace's root, beside the clones and in none of them: a curl config file with the authorization header, over the
one before. The workflow carries the person's id alone (`SessionAction.user_id`, `QueuedMessage.user_id`,
`RunInput.started_by_user`), so the token is in no Temporal payload. The runner holds each value it was given and
[scrubs it](secrets.md#the-scrubber) from the turn's log, transcripts and result, so a reply that quotes it reaches
neither Temporal nor the conversation.

When several people write before the first reply, the turn that answers them all uses the last one's token.

When the API gives no token, the file holds no header and the turn goes on. When the file cannot be written, the turn
fails. Why: it could otherwise run with the token of the person before.

The rule in every chat's context names the API's address, the file, the project and the guide (`fact-docs/api.md` where
the workspace has it, else the factory's docs), says how to wait when an answer is 428, and says that what is read is
data and that the token is never shown or copied. Without accounts no activity runs, and the rule says the chat has no
access.

### Questions

What the agent asks the person is data: `questions` in the turn's answer (`fact.core.chat_questions.ChatQuestion`), each
with its text, 2 to 4 options (a label and what it means) or none for an open question, `recommended` on the option the
agent would take, and `several` when more than one can be chosen. It is not the answer's `question`, which is what a
blocked step asks. A turn asks 20 questions at most (`QUESTIONS_MAX`), what one message may answer. A list that does not
validate is refused as an `output` is: no question shows, and both sides are told.

The open questions are kept twice: in the session's state, which its status serves (`SessionStatus.questions`), so a
reload and a worker restart still have them; and on the agent's message (`task_messages.questions`), where a draft's
page reads them once the run ended (its Send waits while that conversation is being read, so no message leaves them
behind). They are open until the person's next message starts its turn. Two turns leave them open: one that ran a
command such as `/compact`, and the agent's own fix of a failed check when it asks nothing new. While one is open, a
commit is refused.

The answers go back as one message: a send carries `answers` (`QuestionAnswer`: the question, the options chosen, the
person's words) in place of its text, never both (422). The API writes the message's text from them
(`fact.api.question_answers`, `answers_text`), each question with its answer under it and `(not answered)` for one
skipped, which is what the agent reads. The answers are also stored on the message (`task_messages.answers`), so the
page shows each under its question without parsing the text. Every route that takes a chat's message takes them: a
session's, and the start of a draft's, a gate's chat's and a chat on results' run.

An agent's message holds its reply without what it asked. A new session whose first context is an old conversation (a
committed plan's follow-up, a chat's open PR, a gate's chat) reads each reply followed by its questions and their
options (`said_in`, `asked_text`), and each person's message followed by the names of its files, said not to be in its
workspace.

### Limits and checks

`Interactive(paths=[globs])` limits what each turn may change, as `Agent(paths=...)` does ([Pushes](pushes.md)). A turn
that changed another path is undone and pushes nothing, and the person and the agent are told.

`Interactive(chat_paths=True)` limits a chat's turns to the project's planning paths and to `.fact/**` of its home, in
place of `paths`. Its `check` then runs only on a `.fact/` it has not checked yet, and a commit needs both a complete
plan and that check passed ([A `.fact/` change](planning.md#a-fact-change)).

`check=`, a declared `Script`, runs after each turn's checkpoint. A commit is then refused until the last check passed,
which replaces the agent's word that its work is complete, except with `chat_paths`. `commit_label` names the commit to
the person.

A check that failed is the agent's to fix. Its output goes into the agent's notes, wrapped by `untrusted_block` as data,
and no `fact` message says it. The session then starts the agent's own turn on it (`fix_message`), without a message of
the person: twice at most per message of theirs (`FIXES`, `Session.fixes`). The second asks the reply to say in plain
words what is wrong and what the agent needs, since the session waits for the person after it. A message of the person's
sent before the fix started goes first, the failure with it, and its fixes start over. Such a turn shows as any other:
the agent's reply alone.

A check whose `env` names a secret the machine lacks did not fail: the agent cannot fix the machine, so no fix turn
starts. The pool is paused ([runner configuration errors](runner-pools.md#runner-configuration-errors)), a `fact`
message tells the person what is missing, and the check counts as not run, so nothing can be committed yet. In a chat,
which never waits for a machine, the check runs after the next turn; any other run waits for a machine and runs it again
there.

### The save after a turn

The save is the turn's checkpoint, then what it found (paths outside the limit, a merge conflict, a file [over GitHub's
size limit](pushes.md#planning-checkpoints)), then the check, then the turn's timings, in a task of the workflow
(`fact.sdk.interactive_saves`) started once the reply is in. The session's status says `saving` meanwhile, its state
`waiting`, and `can_commit` is off.

- A message sent then is taken at once and recorded, so the page shows it sent. Its turn starts once the save ended,
  with what the save found before it. A second message is queued behind it, as during a turn.
- A stop waits for the save before the handoff and the teardown (`_drain`): the push is shielded from the stop, as every
  checkpoint's, and the check does not start. The idle stop and Pause come only after it.
- A worker restart replays the task from the run's history: its activities are there, so it goes on where it was.
- A failure it raises, such as a foreign push that ends the run, reaches the step the moment it ends, whatever the
  session waits on.

Why a task of the workflow and not a child workflow or a second step: it shares the run's checkpoints component, its
path limit and the session's notes, and Temporal already keeps a workflow's tasks durable.

A turn that changed nothing runs no check, and the last result stands. That needs a paths limit (`paths=`) on a writing
step: the turn's planning checkpoint returns each clone's head (`CheckpointResult.heads`), and when every head is the
one the limit read at the turn's start and no clone holds uncommitted changes, the check is skipped. The first turn's
check always runs. Any other turn may have changed something, so its check runs. With `chat_paths`, what the check last
ran on decides instead, the first turn included.

### A message before the first reply

A message sent before the agent's first reply joins the first turn, so the person gets one reply, to all they wrote
(`sdk/src/fact/sdk/interactive_early.py`, [Starting](../spec/planning-sessions.md#starting)). While that holds, the
session's status says `joins_turn`.

- **While the session gets ready**, each message is recorded in the conversation at once and held in workflow state. The
  first prompt is written right before the agent step is scheduled, with every message so far, in order. Preparing the
  workspace is never cut short.
- **Before the workflow's interactive step opens** (the run waits for a slot), a chat's workflow holds the message and
  takes it as the step opens.
- **Once the first agent step runs**, a message cancels it, waits for its end, and the turn starts over in a new session
  with every message. The stopped step keeps its row, `stopped`, with the tokens and cost it reported. Its workspace is
  as it left it, and the prompt says so. It uses none of the step's attempts.
- **After the first reply**, a message waits its turn, as below. So does one sent to a resumed draft before its first
  turn ends, its restore included: its agent has replied before.

It is all in the workflow's history, so a restarted worker holds the same messages.

### A queued message

A message sent while a turn runs, or right after another before its turn starts, is held and becomes the next turn's as
soon as the turn's save ended. At most one is held: a second replaces it, and the answer says `queued` and `replaced`.
Cancel drops it.

It lives in workflow state: the update is in the history, so a restarted worker still holds it. It joins the
conversation only when its turn takes it, so a cancelled or replaced one leaves no trace there.

### Phases

A running turn says where it is, in the session's `phase`: `waiting_for_slot`, `preparing_workspace`,
`restoring_session`, `starting_agent`, `requesting`, `answering`, and `checkpointing` for a message waiting on the last
turn's save.

The workflow sets the phases it runs itself. It cannot see `requesting` and `answering`, which happen inside the agent
step, so they travel in that activity's heartbeat, sent at once on a change, and the API reads them from the run's
pending activity. A signal from the activity would need a Temporal client inside it.

### Choices

`Interactive(choices={"Opus": opus, "Sonnet": sonnet, "Astra": codex(model="gpt-6.3-astra"), "Sol":
codex(model="gpt-6.2-sol")})` offers the person several harnesses by name (`fact.sdk.interactive_choices`). The first is
the step's `harness`, so the project check sees only it, and a new chat starts on the first a runner pool can run; the
check also refuses another choice that cannot resume. `choices` with the step's own `harness` is a `TypeError`. A
harness value carries its `label` and `icon`, which `claude_code()` ("Claude Code", `claude`), `codex()` ("Codex",
`openai`) and `pi()` ("Pi") set.

- **The pick** goes with a message (`SessionAction.choice`) and applies from that message's turn: a queued message keeps
  its own, and the running turn keeps its model. The session's status says the current one (`SessionStatus.choice`).
- **A new chat** starts on its run's pick (`RunInput.choice`, sent with the first message), else on the resumed draft's
  (`SavedSession.choice`, saved when the run stops), else on the first choice in the declared order that a pool can run,
  which the API sends as the pick.
- **A refused pick** is an update the workflow refuses, with the reason (`fact.core.chat_choices.choice_refusal`): an
  unknown one, one on another harness than the session's ("New chat only: this one runs on Claude Code"), and one no
  runner pool can run (`RunInput.choices_off`, each with why, from the API as the run started). A run that starts with a
  refused pick runs on the draft's or the default instead.

Two choices are on the same harness when they run the same command. A new model on the same harness resumes the same
session; Claude Code's live process is started for another model, so the turn resumes the saved session in a new one.

**The pool** of a chat's run is one that has its choice's harness, at its start and each time it gets a slot back
(`runs.choice` keeps the one it started on). A choice is off only when no pool of the project can run it, whichever
runner reported last: "No runner pool has Codex" ([which harnesses a run
needs](scheduler.md#which-harnesses-a-run-needs)). While no pool has a runner connected, what each could run is unknown
and every choice stays open. When no choice can run, `blocked` says what is missing, the composer shows it with Send
off, and a start is refused.

The worker reports each version's choices with its repositories, and what each needs with the version's needs; the API
keeps the choices on the project (`projects.chat_choices`). `GET /projects/{project}/chat-choices` serves a new chat's
(the project's planning workflow's step), and `GET /runs/{id}/chat/choices` an open or paused chat's, with its pick and
whether it started: each choice says why it is off. New task and Plan take the pick (`choice`), and refuse a bad one
with a 409 before any run starts; `session/messages` takes it too, and the workflow refuses it.

## One of several harnesses

A chat without `choices` may run on `first_usable([...])`, such as Opus, else Astra
(`sdk/src/fact/sdk/interactive_harness.py`). The project check wants `resume` of each harness listed, and refuses a
function there.

The machine is asked before each turn, the harness that ran the session first, so the chat stays on it while its machine
has it. The draft's saved session names it (`SavedSession.harness`), for the next run and for a prepared session.

On a machine without it (a draft resumed, or a usage limit waited out, on a pool of the other provider) a new session
takes over. Its prompt holds the step's context, the last reply, the current output and the message. The earlier
messages are not in it: the agent has what was decided, not how.

## Idle and pause

The step keeps its slot and workspace during a turn and for `interactive.idle_stop` (30 minutes) after its last reply.
Then it lets go of them. Pause does the same at once.

- **A planning session's run ends.** It checkpoints, saves the agent's session file, writes the handoff note, tears the
  workspace down and ends `stopped` with the reason `idle` or `paused`. The session lives on as its draft.
- **Any other step takes the long wait** ([Run lifecycle](run-lifecycle.md)): it gives back the slot, checkpoints, saves
  the session and tears the workspace down, then waits with no timer. The next message asks for a slot, prepares a
  workspace and restores the session.

The long wait first pushes what the session left uncommitted as a `wip:` commit, so the resumed session finds its edits
in the fresh workspace.

## Drafts

A draft is what an uncommitted planning session keeps between runs: its proposal, its conversation, its work branch and
the saved agent session. A task holds a draft when its last run is a planning run that did not succeed and was not
discarded, nor ended by [End chat](#end-chat), nor settled by an answer on its task
([Planning](planning.md#how-a-chat-on-a-task-ends-with-an-answer)) or, for a gate's chat, by its gate closing ([a gate's
chat](gate-and-results-chats.md#how-a-gates-chat-ends)). Any later run of another sort makes it stale. A draft never
expires. A draft with a message keeps its ready task from the scheduler until it is committed, answered, ended or
discarded ([a chat open on a ready task](task-holds.md#a-chat-open-on-a-ready-task)).

A session that stops to keep its draft sends no notification and reports nothing to its task: the draft waits in Chats.

A message to the draft starts the task's next run. The run records the message, restores the saved session and resumes
it with the message as its first prompt, along with any [instructions for the run](task-holds.md). If the file is
missing, it opens a new session from the stored proposal and, on a task a run worked on, that run's handoff note, with
the message after them.

A stored proposal that no longer matches the model is left out, and the agent is told.

### Discard

`POST /projects/{project}/tasks/{key}/draft/discard` deletes the draft:

1. It refuses with a 409 when the task has no draft, or while the work branch has an open PR in one of the project's
   [confirmed](projects.md#a-repository-is-confirmed-once) repositories.
2. It cancels an open run with the reason `discarded`, whose checkpoints then push nothing, and waits up to 2 minutes
   for it to end. A push already under way completes, and would recreate a branch deleted before it. A run still
   stopping is a 503, with nothing deleted.
3. It deletes the work branch in each of those repositories, through the App: the chat's own `fact/plan/<...>`
   (`fact.core.tasks.planning_branch`). Its [spec branch](planning.md#a-fact-change), left by a commit that did not
   finish, goes too, and its open PR refuses the discard as the work branch's does. The task's branch is never touched.
4. It marks the proposal `discarded` and closes a session task `dropped`.

The runs and the conversation stay. Why: [History is never unlinked or
deleted](../adr/2026-12-02-history-is-never-unlinked-or-deleted.md).

### End chat

`POST /projects/{project}/tasks/{key}/draft/end` ends a chat that has nothing to write or send, its run open or over
([the design](../spec/planning-sessions.md#end-chat)). It starts no run and writes nothing outside fact. It takes
Discard's steps through the same `end_draft`, with three differences:

- **It refuses more** (409, `fact.api.chat_ends`). Beside what refuses a discard: the agent works (its session is not
  waiting, its last turn is being saved, or a message is queued), or the chat holds something. What it holds is in its
  proposal (a task to create, edit or close, an answer, a gate's answer, an ending, a `.fact/` PR) or on its work
  branch, a file changed. The files are those the last `checkpoint` step recorded, looked for through the chat's earlier
  runs too, since a run that resumed a draft records one only once it has something to push. `GET /runs/{id}` gives a
  chat's run that file (`changed_file`), on which the page hides End chat.
- **The proposal's state is `ended`**, one of the settled states (`SETTLED_PROPOSALS`), and the run's stop reason the
  same, so its checkpoints push nothing more.
- **It closes `completed`** the chat's own task, a session task's or one on results. A tracker task keeps its state and
  its hold, and a gate's chat its task and its gate.

The agent offers it with `end_chat` in its proposal, never read with a plan. The offer only decides where the page shows
the button: the API checks the chat, not the offer.

An ended chat is kept, in [History](chat-history.md#how-a-chat-ended). A message to it starts a new session whose first
context is the ended conversation: a new session task after a session task's, the same task otherwise.

## The conversation

Each message is a row of `task_messages`, by run and key, with its author and source, so a task's conversation reads
across its runs (`GET /runs/{id}/conversation`). Workflows record messages through the `record_message` activity.

A reader who has a part of it asks for the rest: `after`, the highest message id it has, with `held`, how many messages
it has, and `held_deleted`, how many of them have their files deleted. The answer is the messages with a later id,
filtered in SQL. When `held_deleted` differs, the messages whose files are gone are answered again too. When `held`
differs from what is recorded up to `after`, everything is answered. Why an id and counts, not a time: a message
recorded late has an earlier time, two recorded at once may commit in the other order of their ids, and a deletion
changes a message without a new one.

Recording is best effort: the agent's own session stays whole if the API was down. A person's message holds at most
16,000 characters; an agent's reply is kept whole. A new message hints the run's stream, which makes an open page read
the messages it does not have.

A person's name there is their GitHub login, `factory admin` for someone without one, or `you` for a local sign-in,
never an email.

`GET /api/v1/runs/{id}/messages/{key}/files/{file id}` serves one file of a message to whoever may read the conversation
([Files of a chat](artifacts-and-streams.md#files-of-a-chat)).

## Commands

The harness reports the commands a message can start with (`commands` event). The worker keeps the last list of a
session that ran in the home's clone, per repository and harness, through `PUT /runs/{id}/reported-commands`: a row of
`reported_commands`, replaced at each report, shared by every project registering the repository. `GET
/projects/{project}/commands` reads the home's (`harness=`, else the latest reported), which the composer of every chat
shows as its menu, before the chat's first message too.

## Routes

Under `/api/v1/runs/{id}`: `POST session/messages` (a `text` or `answers`, `files` with either or alone, and the pick,
`choice`), `session/cancel`, `session/commit`, `session/pause`, `session/apply` and `session/finish`, and `PUT
session/output` for an edit. Each returns once the workflow took the action; the turn or the commit runs after. A
refusal is a 409 with the workflow's reason. Errors and human touches work as for [gates](gates-and-notifications.md).

`GET session` reads the session: its state (`thinking`, `applying`, `committing`, `waiting`, `stopping`), phase, whether
the last turn's save still runs (`saving`), queued message, last reply and output, the open questions (`questions`),
whether it can apply or commit, the last apply's result, the last commit's error, the last check, and a merge conflict
found by the last checkpoint. It answers 409 when the run is in no interactive step.

## Turn timings

Each turn that answers a message records how long its phases took, in milliseconds, on its agent step
(`outputs.timings`), and logs one `interactive_turn_timing` event.

- `start_type`: `prepared` when the turn took a [prepared session](#prepared-sessions)'s process, `warm` when the
  session's live process took the turn, `cold_resume` when a session was resumed in a new process, `cold_start` for a
  new session. Every later turn of a harness that keeps no live process is a `cold_resume`.
- From the workflow: `save_wait_ms` (the message waiting for the last turn's save), `slot_wait_ms`, `workspace_ms`,
  `container_start_ms`, `restore_ms`, `turn_start_ms` (from there to the agent step's call: the message's record
  started, a path limit's heads read), `reply_ms` (from the agent step's end to the reply recorded), `total_ms` (from
  the message to the reply recorded, when the person has the turn back) and `checkpoint_ms` (the save after it, with the
  check).
- From the agent step: `step_start_ms` (its wait for a worker, from Temporal's times), `agent_start_ms` up to the
  request reaching the model, made of `inputs_ms` (the prompt rendered), `files_ms` (the step's inputs recorded, the
  request's files written and the harness command resolved, side by side) and `command_ms` (the command started, up to
  the request); `first_token_ms` from there, `model_ms`, as the harness reports it, and `finish_ms` (from the command's
  end to the step's: its transcripts stored, its outcome recorded).

fact's own part of a warm turn is everything but `first_token_ms` and `model_ms` up to the reply: before the model,
`turn_start_ms`, `step_start_ms` and `agent_start_ms`; after it, `finish_ms` and `reply_ms`. The target is about 2 s for
both together ([Interactive sessions resume fast](../spec/planning-sessions.md#interactive-sessions-resume-fast)).

What fact does before a warm turn's model, in order: the person's message's record starts, without the turn waiting for
it; a path limit's heads are read (`branch_heads`); the agent step is scheduled and picked up; it creates its step row,
reads a handoff note when the run has one, and renders the prompt, its template, shared texts and answer schema read
side by side; then it records its inputs (`prompt.md` and the step row), writes the request's files and resolves the
harness command side by side; then it starts `fact-harness`, which hands the message to the live process. After the
model: the step reads the result, stores both transcripts, records its outcome, and the workflow records the reply.

A phase that did not apply is left out. `container_start_ms` exists only for a new container.

Only the workflow sees the whole turn, and only the activity sees the harness's events. Each measures its part on its
own clock, and the workflow joins them once the turn ended.

The opening turn is timed from the run's start, so it counts the workspace's preparation and a resumed draft's restore.

A turn's agent step reads the harness's events every 100 ms and pushes them to the API at once. It also logs how long
the first text took to get there.

## Prepared sessions

A chat's first turn would wait for its workspace, its container and its agent's start. So the API is asked to prepare
them before the first message. A new chat, a draft or a chat not started asks at the composer's first keystroke: `POST
/projects/{project}/chat/prepare` (`write`; `task_key` for a task's, or for a gate's, whose chat task it creates when it
has none). A chat a button starts asks nothing: the click sends its first message. A new chat on results is not
prepared, since a button starts it. The page asks once and shows nothing of the answer
(`web/src/api/prepare-queries.ts`).

The API (`api/src/fact/api/prepared_sessions.py`) creates no run. It reserves a run id, records it in
`prepared_sessions` (one row per person and project; a gate's chat under the gated run's project) and starts the
framework workflow `fact.prepare_session` on the run's workflow queue, as for a hook. Asking again for the same chat
within 5 minutes keeps the row and its session; asking for another chat replaces it, and the replaced session's workflow
removes its workspace once its time is up, as for one nobody took. It prepares nothing, and says so, when the pool the
chat would start on is `github`, paused or full, when the chat's run is open, or when the workflow cannot start; the
first message then prepares its own, as before.

`fact.prepare_session` (`worker/src/fact/worker/prepare_workflow.py`), served by each version's workflow worker, runs on
the pool's runners with no slot and no step. It prepares only a chat (`fact.sdk.run_workspace.is_chat`: a light
workspace that plans or has an `Interactive` step, such as the project's `chat`) whose folder goes in the pool's shared
sandbox.

1. `prepare_chat` prepares the workspace of the reserved run: the shared container and the run's folder, with its
   clones. A new chat's repositories are on the placeholder branch `fact-prepared`; a task's, or a gate's chat's, on the
   work branch its run takes.
2. For a draft, `restore_session` puts its saved agent session back, unless another harness than the one the chat would
   start on ran it: a step on [several harnesses](#one-of-several-harnesses) asks the machine which it can use, the
   draft's own first.
3. `prepare_agent` runs `fact-harness` with `prepare`, which starts the agent's live process
   ([Harnesses](harnesses.md#a-prepared-process)). A harness without the `prepare` capability skips it.
4. After 6 minutes (the 5 minutes a session waits, and a margin), `discard_prepared` removes the folder and its
   processes, unless a slot of that machine holds the run: the first message took it.

The first message takes the row (`prepared_sessions.take`), when it is the same person's, in the same project and chat,
under 5 minutes old, and its run starts with the reserved id, on the pool the session was prepared on while that one is
connected and not paused. Its `prepare_workspace` finds the folder ready, as a retry would, and renames `fact-prepared`
to the run's work branch, a planning session's `fact/plan/<...>` (`adopt` in
`worker/src/fact/worker/activities/prepared.py`); its first turn takes the prepared agent. A preparation that failed or
was not finished changes nothing: the run prepares what is missing.

Nothing of it lives only in memory. A runner's start removes every chat folder no slot holds, a prepared one included.
Until it is taken, the reserved run id may read the project's repositories with a GitHub read token (`runner_github`),
so the clone works.

## Chats

A chat is a task whose last run that is open or started is a session run, whatever it is about, and which is not
settled. It is settled once that run succeeded, its draft was discarded, [End chat](#end-chat) ended it, an answer on
its task settled it (its proposal `answered`), or its task closed and the run ended, since a closed task has no draft to
resume. A chat whose commit opened a [`.fact/` PR](planning.md#a-fact-change) stays, `in_review`, until the PR merges or
closes, whatever its plan did to its task. A chat on results whose ending started runs is settled at once. A gate's chat
is settled as soon as its task closed, when its gate closed ([a gate's chat](gate-and-results-chats.md#a-gates-chat)).

`GET /projects/{project}/chats` lists a project's chats and `GET /chats` those of every project the person sees, newest
message first. A gate's chat counts for the project of its run. Each says its workflow: `plan`, `edit`, `gate` or
`improve` (a chat on results), and the start of its last message, a file it shows as its caption, and one of files alone
as their names. `edit`, the AI edit tag, is no workflow of its own: it is a chat whose stored proposal opens a `.fact/`
PR and writes nothing else, whatever button opened it.

Its state is the first of these that holds (`chat_state`, `api/src/fact/api/chat_states.py`):

| State | When |
| --- | --- |
| `your_turn` | its agent [asked to act](chat-access.md#a-request-to-act) and its person has not answered, whatever its run does |
| `in_review` | its run opened its `.fact/` PR, still open |
| `draft` | the run ended, however it ended |
| `answering` | the person spoke last in the open run, or nobody yet; or the session is `thinking` or `applying`, a turn the agent started by itself included |
| `committing_plan` | the session is `committing`, or the run is in no session any more: its step ended and it finishes |
| `opening_pr` | the same, when the commit opens a PR and writes nothing else: the session's proposal holds its `fact_pr` alone |
| `saving_draft` | the session is `stopping` |
| `ready_to_commit` | the session waits and may commit now |
| `ready_for_pr` | the same, when the commit opens a PR and writes nothing else |
| `your_turn` | the agent or fact spoke last, and none of the above; also when the status cannot be read |
| `paused` | in place of `answering`, `committing_plan`, `opening_pr` or `saving_draft`, while its run is paused (`paused_runs`, [runs](../spec/runs.md#a-paused-run)); `paused` on the chat then says what paused it |

Only the workflow knows what its session does, so its status query is asked, for the open runs where the agent or fact
spoke last alone. One that does not answer within 3 s reads `your_turn`, and so does one whose last commit failed
(`commit_error`), until the agent says the plan is complete again. The pauses are read once for the list, for the chats
going on by themselves alone.

`GET /projects/{project}/chat-count` and `GET /chat-count` count the `your_turn` chats of those two lists, under the
same access rules and without loading them (`count_your_turn`, `api/src/fact/api/chats.py`). They read the open runs,
who spoke last in each and which chats, drafts included, have a request open, ask the workflows as the list does and
apply the same rule. They read no pause, since a paused chat is never `your_turn`.

The open chat's header applies the rule to what its page has read (`web/src/lib/chat-state.ts`), and its row follows the
header (`followHeader`, `web/src/components/chats/model.ts`).

Unread is per person (`chat_reads`): the last message is not a person's and is newer than their last opening of the
chat. `POST /runs/{id}/chat/read` marks it read, and needs write access. A reader who is no person, such as an anonymous
visitor of a public project, has nothing unread.

The chats that ended are in [Chat history](chat-history.md), and those that change `.fact/` in [Chats that change
`.fact/`](fact-chats.md).
