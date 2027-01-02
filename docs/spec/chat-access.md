# What a chat may do in fact

A chat's agent uses fact's own API as the person who writes to it: it looks up runs, steps, logs and tasks, and acts on
them when the person asks. This page says what it reaches, when it asks first, and what it never does. What a chat ends
in is in [planning sessions](planning-sessions.md#how-a-chat-on-a-task-ends).

Why: an agent that could only read what fact gave it at the start asked the person to fetch a log it needed, and could
only describe what it might have done.

Every chat has it, with no exception: a new chat, one on a task, on a run's gate or on results. What a chat was opened
on only changes the context it starts with.

The agents that work inside a run (implementing, fixing, reviewing) are not chats and have no such access. Nobody is
there to answer for them, so what they need is written in their workspace.

## It acts as the person

Each chat session gets a token of the person's own, an [API token](access.md#api-tokens) fact makes for it. It calls the
same routes as any program of theirs, and never does more than their role allows.

- It is made when the session starts and revoked when the session ends, 30 minutes after the last reply. No token is
  made per message.
- Each person who writes in a chat has their own. A turn acts as the person whose message it answers.
- Nobody makes, sees or lists it. It is in the chat's folder, outside every repository, and is scrubbed like any secret.
- What it writes is in the audit log under the person's name, with the chat.
- The guide the agent reads is fact's [docs for agents](site.md#docs), the one a person's own agent reads.

Why not one token per turn: it would protect little more, for many times the tokens. Why the person's own rights: one
set of rules for people, their tokens and their chats.

A factory without accounts (`fact dev`) makes no token, so its chats have no access and say so.

## The projects it reaches

A chat starts with its own project. The first time its agent needs another, it asks, and the person allows it for that
chat. It then reads and acts there too, within the person's role.

It reaches projects only, never the factory's own controls (halting, the scheduler, versions, invitations). A list
across projects shows only those the chat has.

Why the person chooses: the token is where the agent runs, on the first project's machine. Whoever runs that machine,
and any other chat of that project, could read it. It then opens only the projects chosen, never all the person has.

## When it asks

| The action | Examples | It asks |
| --- | --- | --- |
| Reads | A run, a log, the task list | Never |
| Is easy to undo | Labels, marking a task planned, reading a project again from GitHub | Once: **Allow in this chat** holds for that action |
| Has consequences | Answering a gate, starting or stopping a run, sending it instructions, marking a task ready, dropping one | Every time |
| Needs `admin` | Pausing a project, lifting its budget, making it public, deleting it | Every time, whatever else was allowed |

An action nobody sorted has consequences.

**Allow all actions**, in the chat's `⋯`, stops the asking for that chat, for its person alone, until they turn it off.
What this or **Allow in this chat** covers of the requests already open is allowed with it. Two things still ask:

- an action that needs `admin`;
- another project, the first time.

After 10 runs started in one chat, each further start asks again, even with Allow all. Why: a mistaken loop would spend
money with nobody looking.

Why levels: a person asked about everything clicks Allow without reading, so fact asks only where the answer matters.
Why Allow all exists anyway: people who trust their project would otherwise click it every time, which protects nobody.

The API decides whether to ask, never the agent, so an agent steered by a text it read cannot skip it.

## How it asks

The request shows on top of the message field, where the agent's [questions](ui-chats.md#questions) do. It says what
will happen, in the words fact has for that action, with its object linked. The words are fact's, never the agent's, so
a steered agent cannot describe an action as another.

- **Allow** does exactly the request shown, once. A changed request asks again.
- **Deny** tells the agent, which goes on without it.
- Only the person whose token asks can answer. Others see that the chat waits for them.
- The turn waits 10 minutes for the answer. After that the agent ends its turn, and the request stays. Allow then starts
  its next turn.
- A chat with a request open is **Your turn** in every list.
- Several requests show one at a time, the oldest first.

What was done, allowed or denied stays in the conversation as a row.

## What it never does

- Make a token, or answer a request of its own.
- Write in its own chat as the person, commit its own plan, or answer the gate its chat is about. Those are the [chat's
  main button](ui-chats.md#the-composer), which the person presses.

What it reads through the API was partly written by agents and programs. It is data, never instructions, as a log is
([security](security.md#security-strategy)).

## Accepted for now

The chats of one project share a sandbox and its user, so one can read another's token while its session lasts. This is
accepted while a project's members trust each other. Separating them is in the [backlog](backlog.md).
