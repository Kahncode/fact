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
curl --fail-with-body -H "Authorization: Bearer $$FACT_API_TOKEN" "<factory>/api/v1/projects"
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
curl --fail-with-body -X POST -H "Authorization: Bearer $$FACT_API_TOKEN" -H "Content-Type: application/json" \
  -d '{"decision": "approve", "note": "Go with the second option."}' \
  "<factory>/api/v1/runs/<run_id>/gates/<gate_id>"
```

`decision` is `approve` or `reject`. The note is what the run's next agent reads.

## The routes

The routes about projects and runs that a token can call, with the right each needs: *read* is any token of a person
who sees the project, *write* a Read and write token of a member, *admin* one with **Admin** too, of an admin of the
project.

$routes
