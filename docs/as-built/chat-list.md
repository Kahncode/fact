# The list of chats

What counts as a chat, and the state, count and unread mark the API gives each. How a chat's turns work is in
[Interactive sessions](interactive-sessions.md).

A chat is a task whose last run that is open or started is a session run, whatever it is about, and which is not
settled. It is settled once that run succeeded, its draft was discarded, [End chat](interactive-sessions.md#end-chat)
ended it, an answer on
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
