# The web app

How `web/` is built and behaves on every page: stack, routes, the API client, the shell, the command box, shortcuts,
live updates, sign-in and access, theme, telemetry and tests. What each page shows is in [web pages](web-pages.md) and
[the web app's chats](web-chats.md), the design system in [design](../design/README.md), and the rules a change follows
in `web/README.md`.

## Frontend tech

The UI is a React single-page app in strict TypeScript, built with Vite and pnpm, using TanStack Router and Query,
Tailwind CSS and shadcn/ui. There is one API and no page that needs server rendering, so there is no Next.js.

TypeScript is held at 6.0 because typescript-eslint supports only versions below 6.1.

The fonts are npm packages bundled into the build, so no request goes to a font service and no font file is committed.

### Serving

`fact dev` starts Vite's dev server on 5173, which proxies `/api`, `/auth` and `/docs/agents` (the [docs for
agents](api.md#the-docs-for-agents), whose links are on the UI's address) to the API. The proxy keeps the request's
host, so the session cookie belongs to the UI's own origin.

`pnpm dev:hosted` (`web/vite.hosted.ts`) proxies `/api` to `app.sofact.dev` instead, with the person's API token as the
Bearer token. It drops cookies both ways, since a browser shares them between the ports of a host, and refuses calls
from another origin, which the token would otherwise authenticate.

A pinned factory and the `api` image serve the built UI from `web/dist`, which is never committed. The API answers
`index.html` for any path no route takes outside `/api`, so a reload or a shared link opens the app there. An unknown
API path still answers 404 JSON. `index.html` is sent with `Cache-Control: no-cache`, both at `/` and as the fallback
for a UI route, so a browser asks for it again on every load and a reload after a deploy gets the new bundles it names;
so are the service worker (`sw.js`) and the manifest, by Vite's servers too, so a deploy's worker replaces the last one
at the next visit. `index.html` also carries `Content-Security-Policy: frame-src 'self'`, for the [pages a chat
shows](artifacts-and-streams.md#files-of-a-chat). The other files keep their headers.

The UI speaks to the API only over HTTP.

The bottom-right corner shows the fact version and commit the API runs, read every minute, since an API restart sends no
change hint. The UI's own commit shows beside it only when it differs.

Once that commit differs from the first one the page load saw, a banner under the header (`NewVersionBanner`, a neutral
`Callout`) says a new version of fact is available, with a Reload button. It compares with the first commit seen, not
the UI's own, which may never match the API's and would bring the banner back after every reload. It shows only in a
built UI, since the dev server's API restarts on every new commit, and it never reloads by itself, which could lose a
half-written message or form.

## Routes

Routes are declared in code, not generated from files, so a fresh clone type-checks with no code generation step first.

A path level holds fixed words or one parameter, never both, and `src/router.test.ts` fails otherwise. Why: [URLs are
namespaced, never reserved](../adr/2026-11-30-urls-are-namespaced-never-reserved.md). A chat's level takes a task key or
`new`: a key always holds a `:`, so `new` is never one.

Outside a project: `/`, `/inbox` and `/chats` (Home's tabs Overview, Inbox and Chats), `/projects`, `/new/project`,
`/github/installed` (no page: it redirects at once, see [web pages](web-pages.md)), `/account/api-tokens`, `/admin` (its
Danger zone), `/admin/invite`, `/admin/danger-zone`, `/login` and `/admin/login`. A project is at `/projects/<project>`,
its tabs Home, Inbox, Chats, Tasks, Runs, Insights, Improve and Settings. There is no page of runs across projects.

A page keeps its view in the URL: filters, the opened item, the open step, the range. Values that are not valid are
dropped, so a hand-edited address still loads.

What one page hands to the next once is in the browser's history entry instead (`src/history-state.d.ts`): the notice of
a deleted project, and that the project switcher opened the page ([the shell](#the-shell)). It survives a reload and
Back, and a copied link does not carry it.

### Back closes what covers the page

Every `Dialog` and `Sheet` calls `useCover` (`src/lib/covers.ts`), which gives it an entry of its own in the browser's
history while it is open. Back closes the topmost and leaves the page as it was. Closed any other way, the entry is
stepped back over. A dialog opened from a sheet takes over its entry, and a navigation from either leaves from the
page's own entry, so no dead Back stays between two pages.

The router never hears of these entries: they are written past it, and a move between them is stopped before its
listener. Why: for each entry it hears of, it loads the page again and scrolls it to its top.

A page shown full screen can add entries of its own to the browser's history (a link to `#section`), which Back takes
first. Closing it steps back over them one at a time, waiting up to 300 ms for each.

## Calling the API

Every call goes through one typed client over types generated from `api/openapi.json`.

A refused call becomes one sentence, through one helper: the API's own message, each invalid field with its problem
(`note: at most 4000 characters`), or the status and its reason phrase. Raw JSON never shows.

### Text limits

A text field takes its limit from `src/api/limits.ts`, generated from the same snapshot: the maximum length of every
string of every request body. Before it, an answer over the API's limit was refused with an error the person could not
read.

The generated types drop these limits, and importing the whole snapshot into the bundle for a few numbers would cost
about 420 KB. A small generated file keeps the UI on the API's numbers, with the same check against staleness.

A field shows a counter from 90% of its limit, and past it an error, with its form's button off. The length counted is
the text as typed. The API trims it first, so the UI never lets through a text the API refuses.

## The shell

From `lg` the header holds the project switcher, the command box, the `?` button, the inbox icon with its unresolved
count across projects, which opens `/inbox`, the chats icon with every project's Your turn count, which opens and closes
[a chat over the page](web-chats.md#a-chat-over-the-page) and on the Chats pages and outside a project opens `/chats`,
and the user menu. Under them are a project's tabs, or Home's.

The two login pages have no frame around them. An onboarding project shows no tabs, since it has one page.

Picking a project in the switcher opens the page you are on in it, or its closest parent
([ui](../spec/ui.md#switching-project)). `projectTarget` and `homeTarget` (`src/lib/switch-project.ts`) work the link
out from the location alone, so the switcher reads nothing to do it: a detail page gives its list, a filter that names
something of one project is dropped, and each search goes through its page's own parser.

What only the opened page can know is its own fallback. The link marks its navigation with the project picked
(`switchedTo` in the history state), and `useSwitched` (`src/lib/switched.ts`) says whether this page was opened that
way. Once the read the page already makes has succeeded, a marked page that lacks what was carried over replaces its
history entry, which also clears the mark: Insights of a workflow the project does not define goes to the overview, Runs
drops such workflows (and the stage filters when none is left), and a scorer it does not have goes to Scorers. An
address opened by hand has no mark, so a link to a workflow no longer defined keeps its page.

The mark names the project, not only that there was a switch: while a navigation is pending the location is already the
new one, and the page being left must not act on it.

### The narrow layout

Below `lg` (1024 px) the shell takes the [narrow layout](../design/patterns.md#the-narrow-layout). `useNarrow`
(`src/lib/narrow.ts`) follows the window through `matchMedia`, and the shell renders the narrow header
(`shell/narrow-header.tsx`) and the bottom bar (`shell/bottom-bar.tsx`) in place of the wide header and the floating
version line. A component never mounts twice with one copy hidden by CSS. jsdom has no `matchMedia`, so a component test
renders the wide layout unless it stubs one.

- **The header** is one row of 56 px: the logo, the project switcher with the page's name under it (`pageName`,
  `shell/tabs.ts`), the search icon, which opens the command box across the row, the chats icon with its count, which
  opens [a chat over the page](web-chats.md#a-chat-over-the-page) full screen and is not on the Chats pages, and the
  avatar. Keyboard hints (`Kbd`) are hidden.
- **A detail page** declares itself with `useNarrowFrame({ back, title, line, bottomBar })`: Back takes the logo's place
  and the list's name the switcher's, or `title` when the page names itself (an open step, an open chat); `line` shows
  under it; `bottomBar: false` hides the bar. An open chat also gives its `state` and `cost`, which follow the line, and
  `newChat`, which puts New chat in the chats icon's place; one opened over a page sets `back.overPage`, and Back is
  then the history's own. The task, run, benchmark task, comparison, New comparison and experiment pages use it, the
  Chats pages' open chat, and so do the Inbox's opened item, a run's open step and Insights' open stage, whose list, run
  or dashboard is the same address without the item, the step or the stage (`back.inPlace`, Home's Chats too;
  `back.search` is what stays in that address, as the dashboard's workflow does). Back takes the history's previous
  entry when it is that list, else the list's address with the search it was left with (`rememberLocation`,
  `backTarget`), a cache of the tab's own navigation that a reload only empties.
- **The bottom bar** reads the tab lists of `shell/tabs.ts`, which the wide tab rows read too: a project's Home, Inbox,
  Chats and Tasks, then More with the others the viewer may see; Home's tabs outside a project. It sticks to the
  window's bottom at the end of the frame, so it takes its own room and never covers the end of a page. A project's bar
  is one component whoever looks: once the session is known, only the counts and the tabs the viewer may see are added,
  so its links stay the same elements and a tap that started before still lands.
- **Menus** (the switcher, the avatar's, which ends with fact's version there) open in a `Sheet`. A sidebar is one
  button under the title (`SideNav` in `SideNavInSheetContext`, set by `WithSidebar`), and a header's other actions
  (`second` and `more` of `HeaderActions`) sit in a `⋯` sheet (from `lg`, `second` is in view and `more` in a `⋯` menu,
  `MoreActions`) where each `Button` is a row (`SheetRowsContext`, reset inside a `Dialog`, so a confirmation an action
  opens keeps a dialog's buttons). The sheet closes on a pick and stays mounted hidden, so an action's error is drawn
  through `OutsideSheet`, in the header beside `⋯`.
- **A list's Filters button** (`FiltersSheet`) is rendered by the list, which owns the filters, and drawn through a
  portal in the place `Page` keeps for it (`NarrowToolbarContext`): beside the sidebar's button, else beside the title.

The Inbox and Chats tabs carry their counts in the inbox icon's `CountBadge`, at every width: a project's Inbox tab how
many of its tasks need the person (`useNeedsYouCount`), Home's the inbox icon's (`useInboxCount`), and the Chats tabs
Your turn (`useYourTurnCount`), all in `shell/tabs.ts`. A signed-out visitor sees none, and neither header icon.

While the kill switch holds, a banner tops every page for anyone signed in. So does one while a breaking upgrade holds
the factory (`UpgradeBanner`, read from the session's `upgrade`, [upgrades](upgrades.md#a-breaking-hosted-deploy)):
nothing new starts, and work resumes by itself. A project's most severe problem tops each of its pages for whoever may
write it, and opens to the others ([project problems](project-problems.md#the-banner)).

## Command box

The header's box finds projects, tasks and runs through `GET /api/v1/search`, and pages and page actions in the browser.

With no text it lists the last 8 tasks and runs opened in this browser, the page's actions, then the pages. With text it
lists the actions and pages that match, then what the search found. Results show only for the text they answer, sent 150
ms after typing stops.

A page registers its actions with the function its own button calls, so the box has no path of its own. It never offers
anything that starts work, stops a run or answers a gate, even behind a form: a stray Enter must do no harm. New task is
allowed because it only opens an empty chat or its prompt.

**Sync from GitHub** is offered when the text names an issue, because a new issue is not in fact's copy until the next
sync pass and search alone cannot find it. It reads the tracker and opens the task's page.

A viewer who may only read gets no action, and Settings is listed only to those who may open it.

## Shortcuts

Every shortcut is declared in one registry by the component that owns it, while that component is mounted. One listener
dispatches the keys, and the `?` sheet lists what is registered, so the sheet always shows exactly the keys that work on
the page.

A page's shortcuts come before the global ones. No plain key acts while typing in a field (a focused checkbox is not
one) or while a dialog is open; a Ctrl or ⌘ combination still works in a field. There is no remapping, and the only
sequences start with `g`, whose second key counts for 1.5 seconds.

| Keys | Where | What |
| --- | --- | --- |
| `/`, Ctrl/⌘ K | Everywhere | Focus the command box |
| `g h` | Everywhere | Home |
| `g t`, `g r`, `g n`, `g s` | Everywhere | The project's Tasks, Runs, Insights, Settings. Outside a project, `g t` and `g r` open Projects, `g n` and `g s` Home. |
| `g p` | Everywhere | The project switcher |
| `?` | Everywhere | The list of shortcuts |
| `j`, `k`, Enter | Lists | Move between rows, open one |
| `c` | Tasks, Chats | New task, New chat |
| `a`, `x` | Inbox | The open card's main action, its Stop (or a choice's second button) |
| `1` to `4` | A chat whose agent asks | Pick that option of the question shown |
| `1` to `4` | A run's question with options, wherever its card shows | Answer the gate with that option |

A shortcut that did not act lets the key keep its default, so Enter on a focused button in the Inbox is the button's.

## Live updates

The app holds one stream on `/api/v1/stream`, which sends hints that a run, step, notification, project or task changed,
or that a chat got a reply, never the change itself. The UI refetches what shows it ([artifacts and
streams](artifacts-and-streams.md#change-hints)). How fast is [the spec's table](../spec/ui.md), How fresh a page is.

The stream names the page's topics and reopens when they change: the project on every page of a project, a run's
included since its tabs count the project's chats, else `home`. A project's page also takes `notifications`, since the
shell's counts, and the [cards of chats that are ready](#the-cards-of-chats-that-are-ready), are about every project. A
visitor not signed in gets the project's topic alone.

Every refresh time and poll is a constant of `web/src/lib/refresh-times.ts`; nothing else in `web/src` states one.

### Windows

Each query belongs to a group, read from its key (`web/src/lib/refresh-groups.ts`), and a hint that makes it stale
refetches it once, at the end of its group's window. Every `runs` key is built with `runsKey`
(`web/src/api/runs-key.ts`), whose union of second levels the groups cover, so a name nobody registered fails the
type-check. The windows:

| Group | Window |
| --- | --- |
| The open chat or planning session, its run's state included, and the chats that are ready | 2 s |
| The open run or task, and a project's onboarding and runner pools | 5 s |
| The inbox and every count | 10 s |
| Lists (tasks, runs, chats, projects, Home's sections) | 30 s |
| Insights' numbers, on its tab and on a project's Home | 5 min |

The end of the window, so the last hint is never lost. Why windows: an agent step writes its rows many times a second,
and refetching every list on each hint made a local API unresponsive while runs were active. Insights' are the longest
since each load reads every run of the period, and trends over days do not move with one run
([Insights](insights.md#windows)).

Hints are narrowed too (`isStaleBy`). A step hint concerns only its run's own reads, the chat list and the chat counts.
A chat on results names no run in its key, so any run's hint (never a step's) and any task's of its project concerns it.
A run hint also concerns the lists, Insights, and the open task if the run may be its. A notification hint concerns the
inbox, the counts, and the task lists filtered on `needs_you`, such as Home's Running and Paused, since an answer moves
a task in or out of them. A task hint concerns the task lists, that task's page, Home's rows that need a person, which
show their task's title and are ordered by its priority, and the chats, a chat on results included, which settle when
their task closes. A scorer's own task also concerns the reads that say whether a scorer is held: the scorers' list and
a scorer's own, not its scores.

The list of projects and one project's own reads refetch only on a project's hint, and the chats that are ready only on
a chat's.

What the person does (a message, an answer, a reschedule) refetches at once: the mutation invalidates the queries
itself, outside the windows. So does opening a page or changing a filter.

A query invalidated during its first read is read once more when that read ends (`FreshQueryClient`,
`web/src/lib/query-client.ts`), for hints and actions alike. TanStack Query starts any later read again, but lets a
first one go on, and its answer clears the invalidation: a page still loading when a message was sent kept the state
from before it until a reload. The first read is not cancelled, since a slow one under steady hints would never end.

A change to a task's labels (ready, priority, type, complexity) shows on its page at once (`useSetTaskLabels`,
`web/src/api/task-label-queries.ts`). When the save answers, the page takes the labels it returned and drops any read of
the task still under way, then reads again. Why: a hint may start a read during the save, and its answer, from before
the save, would put the old value back.

In a planning chat, a new chat's first message, one that resumes a draft and a follow-up to a committed plan open what
they started as soon as the start answers, not once the task or the lists were read again (`onStarted` in
`web/src/api/planning-queries.ts`). A person who left the page before the answer stays where they went
(`useWhileMounted`); the popup's chat goes on to what it started, even closed. Every start of a chat, from its page or a
button, keeps the run and message of its answer in memory (`web/src/api/started-chats.ts`), and the chat's page shows
them at once, with no page loader: until the task or the results chat is read, the page stands on what that start knows
(`web/src/lib/started-task.ts` and the like), and the same mounted page takes the read, so the composer keeps its text
and focus. A new session task's first message is its body, shown as the conversation's opening; any other is a message
the conversation records, shown pending until then (`isTaskBody`). A first message with files, or of a chat about
something, is recorded too, so it shows as that message, its files with it, and the opening does not repeat it. The
loader is left to a chat opened with nothing known of it.

### Chats saved on the device

The last 20 chats opened are kept in IndexedDB (`web/src/lib/chat-store.ts`), each with the API's answers its page is
drawn from: what names its run (the task, the gate's chat or the results chat), the run and the conversation. Opening
one (`SavedChat`, `web/src/components/chats/saved-chat.tsx`) puts them back in the app's cache as stale answers
(`web/src/api/saved-chats.ts`), so the page draws them and refetches as for any stale query. Each new answer saves the
chat again. The session's live state is not saved, so nothing is offered to send or commit before a fresh read.

Every read of a conversation after the first, a hint's included, sends what is held (`after`, `held`, `held_deleted`)
and joins the answer to it by id (`web/src/api/conversation-queries.ts`). A chat's new run starts from the messages its
last run held ([the conversation](interactive-sessions.md#the-conversation)).

- **Whose they are.** The store has one owner, the person of the last session check, which every page load waits for
  before it draws. Another person's check empties it, signing out deletes all of it, and each read and write checks the
  owner in its own transaction, so a tab left open after a sign-out in another one saves nothing. While nobody is signed
  in, as once a session expired, nothing is read or saved, and the chats stay for the same person's return.
- **A new UI.** The owner includes a hash of `web/src/api/schema.ts`, set at build: once the API's shapes changed, what
  was saved is deleted rather than drawn by code that expects other fields.
- **Refused.** A 403 or 404 on any of a chat's reads deletes it from the device and from the cache, so the page shows
  the refusal alone.
- **Failures.** An IndexedDB that is missing, full or broken saves nothing, and one that hangs is waited for half a
  second.

### Hidden tabs and lost streams

While `document.visibilityState` is `hidden`, no hint refetches and nothing polls (`web/src/lib/stale-queries.ts`). The
stream stays open and what its hints make stale is remembered. When the tab shows again, each query whose window ended
meanwhile refetches once, and a window still running ends by itself. No hint, no read: the default refetch on focus and
on reconnect is off (`web/src/lib/query-client.ts`). Only the repositories the GitHub App reaches keep a refetch on
focus, since the person comes back from GitHub having changed them.

There is no replay. When the stream comes back after a loss, everything the page shows refetches at once, or once the
tab shows again if it is hidden. A tab shown while its stream is still lost reconnects at once.

### Polls

What no hint tells is polled, never in a hidden tab:

| What | Every |
| --- | --- |
| A session's phase, while a turn, an Apply or a commit runs | 2 s |
| A going run's live status: an instruction's delivery, why it waits | 5 s |
| A running step's input file, until it is uploaded | 5 s |
| What a runner's heartbeat says: the pools, a project's problems, and what shows an open run (its page, its task's, the lists of runs and tasks), as its machine going silent pauses it | 30 s |
| The lists of chats, while one listed goes on by itself or is paused (`isGoingOn`, `web/src/lib/chat-state.ts`), for the same reason | 30 s |
| The API's version, the factory's halt, an upgrade | 1 min |
| Lists and counts, a safety net for a lost hint | 5 min |

Conversations, a gate's chat and a chat on results have no fast poll: each recorded message sends its run's hint.

### Only what shows

The number of chats that are the person's turn comes from `GET /projects/{project}/chat-count` and `GET /chat-count`,
what needs them from `GET /needs-you-counts` and `GET /problems-to-fix`, and the Improve sidebar's numbers from `GET
/projects/{project}/improve-counts`. No page loads a list to show its length. The project switcher reads the projects
and their activity when it opens. The factory's halt and an upgrade share one read of the session.

A step's output follows a stream of its own ([web pages](web-pages.md)).

## Session and access

The browser's session is the API's cookie ([auth](auth.md)). Hosted, the login page signs in with GitHub alone through
Supabase, then exchanges the access token for the cookie once. An account nobody invited comes back from Supabase with
`error_code=signup_disabled` (sign-ups are off): the page says it is not invited, with **Keep me posted** to the landing
page's last section. A 403 from the exchange (no GitHub identity) and a link in an email that no longer works
(`otp_expired`) ask the person to sign in with GitHub. Any other failure shows what failed (`lib/session.ts`,
`returnedError` and `startSession`). Without Supabase's public settings in the build, it asks for the one-time link
`fact dev` prints.

Factory admins have `/admin/login`, the same page with an email field and **Email a sign-in link** below GitHub
(`routes/login-email.tsx`, `shouldCreateUser: false`, so it creates no account). Supabase sends people back only to
`/login`, the one URL allowed, so both ways of signing in from it come back to `/login?redirect=<the admin page>`
(`/admin` when none was asked for), and `/login` shows the email field too when `redirect` is `/admin` or a page under
it. There a link that no longer works says it was used already or is too old, and the field asks for a new one, instead
of asking for GitHub.

A confirmed session is trusted for 30 seconds, so moving between pages does not wait for the API, and any 401 ends that
trust. An API out of reach is not a sign-out: the page shows its own offline state.

A signed-out browser goes to `/login` (`/admin/login` from `/admin` or a page under it) and back to the page it asked
for, except for a page of a public project, which opens read only. A private project and an unknown one look the same to
it.

### Who may do what

The API says what a viewer may do on a project (`read`, `write` or `admin`). The shell reads it once, with whether
anyone is signed in, and one function turns the two into what a page offers. Components ask that function, never the
role, so a signed-in viewer and an anonymous visitor differ only in its answer.

Until the API answers, the viewer may only read, so nothing is offered that they may not do.

`read` shows every page but Settings and onboarding, with each call to action disabled and its tooltip saying why, and a
banner at the top. Nothing is marked read, and the project's problems are neither shown nor asked for. `write` enables
the actions, every chat included, and the setup page, and shows the project's problems. `admin` adds Settings, the
Danger zone and the actions on a project's problems, except Fix, which `write` enables.

Signed out, the switcher, the inbox and chats icons, the tabs' counts and Notify this device are gone too.

An admin page shows "not found" to anyone who is not a factory admin, and the API refuses them its reads anyway.

## Theme

The user menu chooses Light (the default), Dark or System, saved in the browser, so it needs no account. An inline
script in `index.html` applies the choice before the first paint: from the bundle, every load would flash the other
theme.

`scripts/design_system.py` generates the tokens of both themes from `web/design/tokens.json` into the app's CSS and
`web/design/css/tokens.css`, which the design preview and the master mockup load. One source keeps them from drifting,
and CI fails while one is stale.

The terminal colours and the run graph take their colours from CSS variables too, so a theme switch renders nothing
again.

## Telemetry

Both services start only when `GET /api/v1/version` names their key, so dev and tests send nothing. The dev server on
the hosted factory's data gets production's keys and starts neither (`src/lib/telemetry.ts`).

Errors go to Sentry: uncaught ones, and API calls that failed with a 5xx or a network error. A 4xx is a refusal the page
shows, and a call the page aborted is no bug. Such a report carries the method, the route template, the status and the
request id that finds the API's logs; no replay, no tracing, nothing of the person.

The image's build uploads source maps when it has `SENTRY_AUTH_TOKEN` and deletes them, so none is served. A failed
upload only warns.

PostHog gets pageviews alone, by route template, so no project, task or run name leaves the browser. Every other event
is the API's ([observability](observability.md)). The person is fact's user id; a signed-out visitor is counted without
cookies.

## Notify this device

The user menu's switch (`components/shell/notify-device.tsx`, over `lib/notified-device.ts`) asks the browser's
permission, registers the service worker, subscribes the browser to push with the API's public key and sends the
subscription to the API. Turning it off, or signing out, removes both. What is sent and when is the API's ([On a
device](gates-and-notifications.md#on-a-device)).

- **At each load** the app compares its subscription's key with the API's, and subscribes again when the key changed or
  the API no longer has the device.
- **No switch** shows when `GET /account/push-key` is refused: signed out, with an API token (`pnpm dev:hosted`), on a
  factory with no session secret.
- **In view**: each visible tab that is in use or shows a chat says every 30 seconds, and as soon as it changes, in
  which browser it is, how long ago it was used, and which chat it shows, on its page or in the popup over it
  (`lib/in-view.ts`). Fact is in use for 2 minutes after the last key, click, scroll or pointer move. A use after a
  pause of 30 seconds is said at once, as the person may come from another device. A tab that closes, is hidden, or is
  neither in use nor on a chat takes its word back.

The service worker, `web/public/sw.js`, shows, replaces and closes a notification per group, its tag the group's
(`fact-chats`, `fact-tasks`), and opens its target. An open window goes there through the router, never by a reload,
which would lose a message half written. The worker caches nothing.

At zero it shows the group's notification once more, silently, before it closes it. Why: Safari ends the subscription of
a site whose push messages show nothing.

`web/public/manifest.webmanifest` and the worker make fact installable. Browsers offer push and installing only over
HTTPS or on localhost.

## The cards of chats that are ready

The shell reads the chats that wait on the person (`lib/ready-chats.ts`) and shows a card for each new reply the API
marks for this browser (`components/chats/ready-cards.tsx`). A reply's hint reads them again within 2 seconds. It needs
no permission and no push key.

- **A reply shows once.** The page remembers the replies it has met, shown or not. One said before the tab came in view
  shows none: a device was told of it.
- **A press opens the chat** [over the page](web-chats.md#a-chat-over-the-page): in the popup from 1024 px, full screen
  below.
- **A reply's age is the API's** (`said_s_ago`), never the difference of two clocks.
- **Only a person has them.** An API token or a local `fact dev` session is refused the list, and its tabs then say
  nothing of what is in view.

## Install fact

The user menu's row (`components/shell/install-app.tsx`, over `lib/install-app.ts`) opens the browser's install prompt.

- **The offer** is the browser's `beforeinstallprompt` event. `main.tsx` listens from the app's start
  (`followInstallOffer`), as the event can fire before the menu exists, and never calls its `preventDefault()`, so the
  browser's own offer stays.
- **Pressing the row** closes the menu, calls the event's `prompt()` and drops the event, which prompts only once.
  `appinstalled` drops it too. The row comes back with the next event.
- **An iPhone or iPad** fires no such event: outside the installed app the row is `aria-disabled`, with how to add fact
  to the Home Screen under it.
- **No row** in the installed app (`display-mode: standalone`, or Safari's `navigator.standalone`) or in a browser that
  offers nothing. A signed-out visitor of a public project does get it: installing needs no session.

## Tests

Component tests run in jsdom with the API mocked by handlers typed from the same OpenAPI snapshot, so a mocked path,
parameter or answer the API does not have fails the type check. A request no handler answers fails the test.

The mock server starts at the top of the setup file, not in a hook: the API client keeps the `fetch` it finds when its
module loads.

Playwright scenarios run against the seeded API ([seeded data](seeded-data.md)), at least one per page. Each worker has
an API of its own, put back to the seed before every scenario, so scenarios run in any order and at any worker count.

One server serves the built UI to every worker and forwards each request to the API its header names, so the UI stays
same-origin. The build is used because the dev server, sending every module to each new browser context, slowed all
workers to the pace of one.

Every worker signs in once as `fact dev` does, with a one-time code, and its scenarios start with that session, but for
those of the public view, which start signed out.

The theme scenarios render every page the others visit, light and dark; `pnpm e2e:screens` keeps their screenshots, and
the width check's at 390 px, in the git-ignored `web/e2e/.screens/`.

The scenarios run at the desktop's 1280 px; scenarios of the narrow layout run in a 390 px window that takes taps, with
`test.use(PHONE)` for a spec file or one `describe` of it (`e2e/phone.ts`, with the helpers they share: `sheet`,
`openMore`, `openFilters`, `expectNoSidewaysScroll`, `chatSwitch`, `expectFillsWindow`). `e2e/narrow.spec.ts` covers the
shell's frame there. `e2e/widths.spec.ts` opens every page at 390 and 768 px, signed in and, for the public ones, signed
out, and fails when the page scrolls sideways as a whole, or a control stays past the window's edge or behind the bottom
bar.
