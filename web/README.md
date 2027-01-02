# web

fact's UI: a React single-page app in strict TypeScript, built with Vite and pnpm. This page says how to work on it and
the rules a change follows.

- How it works: [web app](../docs/as-built/web-app.md), [web pages](../docs/as-built/web-pages.md) and [the web app's
  chats](../docs/as-built/web-chats.md).
- What it should be: [ui](../docs/spec/ui.md) and the pages beside it.
- How a screen is built: [the design system](../docs/design/README.md), read before designing or changing any UI.
  `web/design/index.html` shows it rendered, and [the master mockup](../docs/design/mockups.md)
  (`web/design/mockups.html`) draws every screen in every state: a change to a screen changes it too.

## Run and check

In `web/`:

| Task                                                                      | Command                                                  |
| ------------------------------------------------------------------------- | -------------------------------------------------------- |
| Install                                                                   | `pnpm install --frozen-lockfile`                         |
| Dev server, against the API on port 8000 (`FACT_API_URL` for another)     | `pnpm dev`                                               |
| Lint, types, component tests, build                                       | `pnpm lint`, `pnpm typecheck`, `pnpm test`, `pnpm build` |
| Browser scenarios                                                         | `pnpm e2e`                                               |
| Screenshots of every page in both themes, desktop and phone               | `pnpm e2e:screens`                                       |
| Regenerate the API types and text limits after `api/openapi.json` changed | `pnpm gen:api`                                           |

`fact dev` starts the dev server by itself. To review the UI on made-up data, run `uv run python
scripts/seeded_factory.py` from the repository root. The rest is in [commands](../docs/guides/commands.md).

CI's `web`, `web-tests` and `web-e2e` jobs run all of these but the screenshots, plus `pnpm gen:api:check`, the file
length check and `scripts/design_system.py --check`.

### On the hosted factory's data

`pnpm dev:hosted`, or **web UI (app.sofact.dev)** in VS Code's launch list, serves this checkout's UI at
`http://127.0.0.1:5176` on the data of `app.sofact.dev`, hot reload included. It runs beside `fact dev`.

It needs an API token of yours ([the API tokens page](https://app.sofact.dev/account/api-tokens)) as `FACT_API_TOKEN`,
in the checkout's `.env` or the environment. The dev server sends it, so there is no sign-in and the browser never sees
it.

- With a **Read** token every action is refused, though its button shows enabled. With **Read and write**, an action
  acts on the real factory.
- The API is the deployed one: a UI that needs an API change runs against a local API.
- Nothing is reported to Sentry or PostHog.

## Rules

### The API

- Reach the API only through the typed client (`src/api/client.ts`).
- Never edit `src/api/schema.ts` or `src/api/limits.ts`: `pnpm gen:api` writes both from `api/openapi.json`, and CI
  fails while either is stale.
- A call is unwrapped by `answered(api.GET(...), "could not load the run")`, which gives its data, or by
  `done(api.DELETE(...))` when its answer has no body (`src/api/refusal.ts`). Both throw the API's reason, after the
  optional words. Only a call that does more, such as accepting a 404 or reading a header, checks `response.ok` and
  throws `refusal(error, response)` itself. No call reads the answer's `detail` itself, and raw JSON never shows.
- A map over an API enum (a status, an outcome, a notification type) is a `Record` keyed by its generated type, such as
  `Record<Schemas["RunStatus"], Status>`, never by `string` with a fallback, so a value missing from it fails the
  type-check. An inbox item's `notification_type` and an output's `state` are any text
  ([why](../docs/as-built/api.md#the-published-api)): check that the value is known before looking it up, as `lookOf`
  (`src/components/inbox/model.ts`) does.
- What a task's labels mean (ready, planned, a human task, the labels no field shows) is asked of
  `src/lib/task-labels.ts`, which ignores their case as the API does. No other file compares a `fact:` or `type:human`
  label itself, except the optimistic label write (`src/api/task-label-queries.ts`), which takes the names from there.
- A refused action shows `ActionError` beside its button. `ErrorState`, given the query's `error`, is for a page or a
  section that could not load.
- A text field takes its limit from `LIMITS`, never a number typed here, and its form is off while the text is over it.
  `src/api/limits.test.ts` lists every limited request field with the file that uses it: add a new one there.
- A prompt for a person's own agent links a page of the docs for agents only through `agentDocUrl`
  (`src/lib/agent-docs.ts`): its `AgentPage` is generated from the API's list, so a page that does not exist fails the
  type-check.
- A button that starts a chat is an `AgentSplitButton` with `useAgentStart` (`src/components/agent-prompt/`), never a
  plain `Button`, and its prompt is written by `chatPrompt` (`chat-prompts.ts`) alone. Text fact did not write goes into
  a prompt through `untrustedBlock` (`src/lib/untrusted.ts`), and a token never does.
- A button or a link that opens a chat uses `useShowChat` (`src/lib/show-chat.ts`) or `ChatLink`, never `navigate` or
  `Link`, so it opens over the page.
- A page about one thing of a project says so in its route's `staticData.about` (`src/lib/page-about.ts`), nowhere else.

### Refreshing

How it works is in [live updates](../docs/as-built/web-app.md#live-updates).

- A refresh time or a poll is a constant of `src/lib/refresh-times.ts`, never a number in a query.
- A query's key decides its window and which hints refetch it (`src/lib/refresh-groups.ts`). A new key goes under the
  root of the rows it shows, with its group and its hints there. A `runs` key is built with `runsKey`
  (`src/api/runs-key.ts`), its name added to that file's union: as a run's own read (`OwnRunRead`) or with a group
  (`RunGroupName`).
- Poll only what no hint tells. When a write sends no hint, add the hint in the API ([its
  rules](../api/README.md#data)).
- A closed menu, sheet, panel or tab reads nothing until it opens, and a count comes from a count route, never from its
  list.

### What a viewer may do

- A component reads `useAllowed()` (or `useReadOnly()`) from `src/lib/access.ts`, never the role nor who is signed in.
  `src/lib/access.test.tsx` fails on a role check anywhere else.
- A new call to action that changes the project, or opens the form that does, is a `Button` with `writes`. A switch,
  select or answer field sits inside `Writes` (`src/components/read-only.tsx`). A viewer who may only read then sees it
  disabled, with the tooltip saying why.

### Actions

- The command box never starts, stops or answers anything, even behind a form: no Run now, Mark ready, Stop, Approve or
  Decline. It navigates and lists safe page actions. New task is there because it only opens an empty chat or its
  prompt.
- An action that deletes what cannot be got back asks to confirm, through the one confirmation dialog. So does Stop
  comparison, which ends many runs at once. Nothing else adds a confirmation.
- Every call to action has its icon, one per meaning (`src/lib/icons.ts`).
- A shortcut is declared with `useShortcuts` (`src/lib/shortcuts.ts`), never with a listener of its own, so the `?`
  sheet lists it.

### Connect a runner

- The rootless Docker steps are the text files of `core/src/fact/core/rootless_docker/`, which `fact runner join` prints
  too: change them there, never in `src/lib/runner-setup.ts`. The master mockup and [the
  guide](../docs/guides/connect-a-runner.md) repeat them: change both in the same PR. `src/mockups.test.ts` checks the
  mockup, nothing checks the guide.

### Empty states

- An empty state is `Empty` (`src/components/states.tsx`), and its `size` is required: `page` whenever it is all its
  page or tab shows, `section` for a panel or a main section, `small` for a list among several. Never a grey line of
  text in place of a list. A list its filters emptied is `NoMatch`. Go through the checks in
  [patterns](../docs/design/patterns.md#empty) each time you add or change one.

### Addresses

- A path level holds fixed words or one parameter, never both. `src/router.test.ts` checks it.

### Time

### Analytics

- The UI sends pageviews alone, by route template (`src/lib/analytics.ts`). Every other event is the API's.

### Tests

- Mock the API with handlers typed from its schema (`src/test/server.ts`). An unhandled request fails the test.
- A page has at least one Playwright scenario, and the theme scenarios render it in light and dark.
- A scenario never reads what another wrote and never depends on running after one: `e2e/fixtures.ts` puts the API back
  to the seed before each.
- The rest is in [testing](../docs/guides/testing.md).
