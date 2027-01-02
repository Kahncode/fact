# Chat history

How the API lists and searches the chats that ended. The list they leave, and a chat's states, are in [Interactive sessions](interactive-sessions.md#chats).

## The list

`GET /projects/{project}/chat-history` and `GET /chat-history` list the chats that ended, under the access rules of the two lists, newest ended first ([the design](../spec/chat-history.md)). `limit` (30 by default) sets the page, `more` says whether others follow, and `after`, the `run_id` of the last row, starts the next page. Why a cursor and not an offset: a chat that ends while the person scrolls would shift every page by one.

What is open and what ended is one rule, in SQL: `open_chat` and `ended_chat` (`api/src/fact/api/chat_rule.py`),
conditions on a run that both lists select on. A task is one row, by the last session run of its newest chat that was
not discarded, whatever ran on it since, and has none while a chat is open on it. Discard marks only the run it ends,
so a draft that a later, discarded run went on with counts as discarded too. A row appears once its session's run has
ended.
A task's closing settles the chat open then, one that started before it (`closed_at`); one a message went on with after
it stays open until it is settled itself. A committed chat whose `.fact/` PR is open stays open, in review, until the
PR merges or closes, even when its plan closed or started its task.

## How a chat ended

| `outcome` | Read from |
| --- | --- |
| `planned`, `updated`, with their `count` | the run's `tasks` output, once it succeeded: the tasks created, else those edited |
| `committed` | a run that succeeded and created or edited no task, one whose plan only closed tasks included |
| `answered`, `ended` ([End chat](interactive-sessions.md#end-chat)) | its `proposal` output's state |
| `pr_merged`, `pr_closed` | its newest change set, which an earlier session of the chat may have opened, when its run has no `tasks` output: it committed a `.fact/` change alone |
| `runs_started` | a results chat's `ending` output |
| `closed` | none of these |

A chat that ended by its PR alone is tagged `AI edit`, whatever button opened it; a gate's keeps `gate` and one on results `improve`.

## The search

`q` searches (`api/src/fact/api/chat_history_search.py`): each word is in the title, in a session task's body (its first message) or in a message of one of its session runs. A word under three letters is looked for in titles alone. On Postgres the messages are matched with `ILIKE` in a subquery of its own, which reads the trigram index `ix_task_messages_body_trgm` (`pg_trgm`); SQLite matches them plainly, and ignores the case of ASCII letters only. A row the title alone did not find has its `passage`, cut in SQL around the first word the title lacks.
