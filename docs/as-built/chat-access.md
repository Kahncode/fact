# A chat's access to fact

How a chat's agent uses fact's API as the person who writes to it: its token, the gate each of its writes passes, and
the requests its person answers. The target is [what a chat may do in fact](../spec/chat-access.md). How the token
reaches the workspace, and what the agent is told, is in [Interactive
sessions](interactive-sessions.md#reading-and-acting-in-fact).

## A chat's token

A chat's agent reads and acts in fact through the API with an [API token](auth.md#api-tokens) fact makes for it. It is
an `api_tokens` row with a `run_id`, the chat's run. `fact.api.auth.chat_tokens` makes it, one per person and run, when
the run's runner asks ([runner credentials](runner-access.md#a-chats-token)).

It writes, with the person's admin role, on the projects its chat has: the run's, and those the person allowed in that
chat. `api_tokens.narrow` keeps their roles on these alone, so a list across projects shows only them. A factory admin
counts as `admin` on them and as nothing elsewhere, so the factory's own controls refuse it (403).

A call about another project asks the person for that project when they can read it, a public one included, and is 404
otherwise. Every write goes through [the chat's gate](#what-a-chats-agent-may-do).

It ends with its run: `api_tokens.use` reads the run's status at each call and refuses the token (401) once it is
finished, however it ended. Why at the call: no path that ends a run can forget to revoke. It also expires a day after
it was last asked for, so a run that never ends leaves none alive.

Its value is an HMAC of the run and the person, keyed by the API's session secret, and not random. Why: a later turn or
a retry gets the same token, while the database still holds only its hash.

The API tokens page and its routes neither list nor revoke it. Deleting the project deletes it with its run.

## What a chat's agent may do

Each write route declares its level for a chat beside its policy, with `chat_act(level, wording)`
(`fact.api.auth.chat_acts`):

| Level | The gate |
| --- | --- |
| `EASY` | asks once per route, chat and person |
| `CONSEQUENCES` | asks each time; a route that declares nothing is this |
| `NEVER` | refuses (403): the person does it in fact |

A route whose policy needs `admin` asks each time, whatever it declares. One whose policy is not a project's (the
factory's, the person's account), or that refuses every API token, is never a chat's. The words of an easy route may say
that one call has consequences (`Said.consequences`), and that call asks each time. `own=True` also refuses the chat's
own run, task or gate, and `starts_run=True` counts toward the 10 runs after which each start asks. A call that starts
several runs, such as a comparison, counts as one. `api/route-policies.json` lists every write route with its level, and
a test compares it.

`wording` builds fact's words for the call from the database: a sentence and its linked object. Without one, the words
are the route's description and its object. A text the agent wrote is said to be there, never quoted. Why: a steered
agent cannot describe an action as another.

The gate (`fact.api.auth.chat_gate`) runs in the route's policy, after the person's role allowed the call:

1. It checks the body as the route will, so a call the route refuses (422) is never asked about.
2. It locks the chat's first run, then looks for the same call: method, path, query and body, hashed. An allowed one
   goes through once, and an open one answers the same request again.
3. Otherwise what the person allowed before in the chat decides (`chat_grants`): that action, or Allow all actions.
   Allowing either also answers that person's open requests which it covers, the chat locked too
   (`fact.api.chat_grants`), so none waits for what was allowed since. An admin action, another project and a start past
   the free ones stay open.
4. When none does, nothing happens. The call is kept in `chat_requests` and answered 428, with the request's id
   (`needs_person`) and the path to wait at (`wait`).

Why 428: an agent must tell it from a refusal (403), and no other route of fact's answers it.

A call let through is a row too, `acting` until `ChatActMiddleware` records it as `done` or `failed`. A failed call has
used its Allow, and asks again. The audit entry is under the person's name, with the chat, the request and how it was
allowed (`once`, `chat` or `allow_all`) in its `detail`. When the route wrote no entry, the middleware writes
`chat.act`.

A chat is named by its first run (`fact.api.auth.chat_scope`), so what was allowed holds over the runs its messages
start. A later chat on the same task starts with nothing allowed.

## A request to act

A call that needs the person is a row of `chat_requests`, which the chat shows (`GET /runs/{id}/chat/requests`): the
open ones over the message field, and what was done, allowed or denied as rows of the conversation. A reader who cannot
read the project it is about sees only that it is in another project. A chat with one open is Your turn in every list
(`fact.api.chat_requests.open_chats`).

Its person alone answers (`POST /runs/{id}/chat/requests/{request_id}`), once. `PUT /runs/{id}/chat/allow-all` turns
their Allow all actions on or off. An answer that holds in the chat, and Allow all actions, also answer the open
requests they [cover](#what-a-chats-agent-may-do), and the agent hears each. Neither can be called with a chat's token.

The agent hears the answer once, one way (`chat_requests.told_at` is claimed first):

- **It waits.** `GET .../{request_id}/answer` holds up to 50 seconds a call, and says to call again until 10 minutes
  have passed since the request. Then it says to end the turn, and the request stays open. Why 50 seconds: a proxy or
  the agent's own command gives up on a longer one.
- **It replied before the answer.** The API sends the session the `answered` action. It starts a turn as that person, or
  waits behind the one that runs, before any queued message. No message is recorded, since the conversation shows the
  answer as a row.
- **The chat's run ended.** The answer starts the draft's next run, as a message to it does
  (`fact.api.chat_answered.start_next_run`), and so does turning Allow all actions on when it answers a request. A chat
  that was committed, answered, ended or discarded takes no answer (409).

A request answered between the agent's last look and its reply is told as the reply is recorded (`tell_answered`).

Each answer is in the audit log (`chat.allow`, `chat.deny`), and so is each turn of the switch (`chat.allow_all`).
