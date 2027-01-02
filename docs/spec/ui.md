# The web UI

How fact's web app is organised: what it is for, its URLs, navigation, keyboard and search, what a reader without write
access sees, and how it stays up to date. Each page has its own document; the look and the shared UI rules are in [the
design system](../design/README.md), and what works on a phone, how tasks link and how tables behave in its
[patterns](../design/patterns.md).

| Area | Page |
| --- | --- |
| Home, projects, new project | [ui-home.md](ui-home.md) |
| Inbox and the Needs you card | [ui-inbox.md](ui-inbox.md) |
| What notifies, and when a notification resolves | [notifications.md](notifications.md) |
| Tasks | [ui-tasks.md](ui-tasks.md) |
| Runs, the run page, step output | [ui-runs.md](ui-runs.md) |
| Chats, the planning view, AI edit | [ui-chats.md](ui-chats.md) |
| Project settings, runners, Admin | [ui-settings.md](ui-settings.md) |
| What stops a project | [project-problems.md](project-problems.md) |
| Insights | [ui-insights.md](ui-insights.md) |
| Improve | [experiments.md](experiments.md), [benchmarks.md](benchmarks.md) |

## The UI is the product

fact is a web app. Everything a person does happens in the UI over the API: starting a run, answering a gate, sending an
instruction, stopping a run, working with projects, tasks and notifications.

The `fact` command only operates the machine the local factory runs on: `fact dev`, `use`, `shutdown`, `cleanup`,
`reset`, `versions` and the development `scheduler` switch. What fact does is never a command; an agent that needs it
calls the running API.

The UI has no scheduler switch, because a factory's point is that it runs. Pausing a project is a project setting, kept
out of the way ([ui-settings.md](ui-settings.md)).

There is no factory settings page: whoever launches fact runs it. The UI shows fact's version, and a factory admin has
[Admin](ui-settings.md).

## GitHub first

fact leans on the tools people already use instead of copying them:

- Code is reviewed in the pull request on GitHub. The run page and the Inbox show each PR's state, CI and review status
  and link to it; fact has no diff viewer for PRs.
- The tracker owns tasks. fact shows and acts on what the factory controls, and links to the tracker for the rest.
- A page fact does not have links to the matching GitHub view.

## Temporal's UI

The factory's own UI is built around runs, steps, PRs and cost. Temporal's Web UI stays one click away, for debugging
the engine: its timeline, event history, pending activities and downloadable history.

Temporal's UI knows nothing of factory concepts: cost, transcripts, logs, PR and CI state, the stage graph, or anything
across several runs. Nothing else in fact depends on it.

A run page shows **Open in Temporal** to factory admins alone, since the hosted Temporal UI sits behind an access gate
only they pass. Every link fact writes to a run, on GitHub or in a notification, is the run's page in fact's UI
([github.md](github.md)).

## Pages and URLs

A path level holds fixed words or one parameter, never both, so a name a person or tracker chose can never shadow a
page. Why: [URLs are namespaced, never reserved](../adr/2026-11-30-urls-are-namespaced-never-reserved.md). The API
follows the same rule.

At the root there are only fixed words:

| Path | Page |
| --- | --- |
| `/` | Home's Overview: your projects first, then what needs you |
| `/inbox` | Home's Inbox: every project's inbox; `?item=<id>` opens an item |
| `/chats` | Home's Chats: every project's chats |
| `/insights` | Home's Insights: [the projects compared](ui-insights.md#insights-across-projects) |
| `/projects` | Every project |
| `/new/project` | New project; `/new/<resource>` for what is created later, such as an organization |
| `/github/installed` | No page: the GitHub App's Setup URL, where GitHub returns after an install or a change of its repositories. It goes at once to the page the install link was on (GitHub's `state`), or Home without one |
| `/admin` | Factory admin pages: `/admin/invite`, `/admin/danger-zone`; `/admin/login`, the [admins' sign-in](access.md#sign-in-is-github-by-invitation), open signed out |
| `/login` | Sign in |
| `/api`, `/auth`, `/health` | The API's own |
| `/docs/agents` | No page: the [docs for agents](site.md#docs), plain Markdown the API serves |
| `/orgs/<org>`, `/settings` | Kept for organizations and a user's own settings |

A project is `/projects/<project>`, whose default page is its Home. Under it:

| Path | Page |
| --- | --- |
| `inbox` | Inbox; `?item=<id>` opens an item |
| `chats`, `chats/<key>`, `chats/new` | Chats, one chat, a chat before its first message |
| `tasks`, `tasks/<key>` | Tasks, a task's page; `tasks/<key>/plan` redirects to the task's chat |
| `runs`, `runs/<id>` | Runs, a run's page |
| `insights` | Insights, per project and per workflow |
| `improve` | Benchmarks, Comparisons, Experiments and Scorers |
| `settings` | Settings |
| `onboarding` | The project's setup checklist, which every path of the project opens until it is live |

Views and filters are search parameters (`?view=`, `?workflow=`, `?range=`), never path levels beside a parameter.

Runs are read per project; no page lists runs across projects. Home is what spans projects.

## Navigation

Navigation is GitHub-like: a project is the first level, as a repository is on GitHub, and most things live under it.
Settings layer the same way: organization, project, then user.

A project's tabs are Home, Inbox, Chats, Tasks, Runs, Insights and Improve, with Settings a little apart. Home has four
tabs: Overview, Inbox, Chats and Insights.

**The Inbox and Chats tabs carry their counts**, in the tab row as in the bottom bar: Inbox how many tasks need you
([ui-inbox.md](ui-inbox.md#inbox)), Chats the Your turn count ([ui-chats.md](ui-chats.md)). A public visitor sees no
count.

Why both: with a count on Chats alone, an Inbox without one read as empty.

On a window from 1024 px, the header is as tall on every page, its tab row empty where there is no project, so the page
below never moves. It holds, in order: the logo, the project switcher, the search box, the inbox and chats icons with
their counts, and the avatar.

**The tabs count one project; the header's icons count every project.** From every page:

- **the inbox icon** opens Home's Inbox (`/inbox`), with how many tasks need you in every project. A project's own inbox
  is its Inbox tab.
- **the chats icon** (`ai`) opens [a chat over the page](ui-chats.md#a-chat-over-any-page), with every project's Your
  turn count. On the Chats pages and outside a project it opens Home's Chats (`/chats`). A project's own chats are its
  Chats tab. The narrow header has this icon too.

Each count is a `CountBadge`, gone at 0. A public visitor sees neither icon.

Why two icons: a chat waits on you as an Inbox item does, and can hold a ready task while it is open, so a reply waiting
in another project is shown from every page, not only from Home. Folding both into one count would hide which of the two
waits.

**The project switcher** names where you are: Home on `/`, else the project. Its button carries no count, at any width.

Why no count there: the Inbox, in view beside it as a tab or in the bottom bar, already shows that number.

- It opens a menu of Home, then one row per project, with a search field. Home's row has no count. A project's row shows
  the project's name, that it is paused when it is, how many of its tasks need you, its runs and its merges of the last
  7 days. It has neither state nor cost: it is for going to a project, not for comparing them.
- Picking a project [keeps the page you are on](#switching-project).
- Its foot has All projects (`/projects`). New project is on that page, not in the switcher.

On a narrow window the tabs are in a bottom bar ([patterns](../design/patterns.md#the-narrow-layout)).

**The avatar** is the GitHub picture, else initials, or a generic icon in a local `fact dev` session. It opens the user
menu: who is signed in and how; **API tokens** ([settings](ui-settings.md#api-tokens)); **Admin**, in a group of its
own, for factory admins and a local `fact dev`; the theme; **Install fact**, where the browser can, and **Notify this
device** ([notifications](notifications.md#channels)); Keyboard shortcuts; and, apart, Sign out. A user's own settings
join it later.

**The theme** is Light, Dark or System, kept in the browser. Light is the default whatever the system's setting. Every
page works in both themes.

### Switching project

Picking a project in the switcher opens the page you are on in that project. A page that cannot exist there opens its
closest parent, and Home is the last resort.

| On | Opens |
| --- | --- |
| A tab, or a view of Tasks or Improve | The same one |
| A task, a run, an inbox item, a chat | Tasks, Runs, Inbox, Chats |
| A new chat | A new chat in that project |
| A workflow's insights | The same workflow, with the range and the open stage; Insights' overview when the project has no such workflow |
| A scorer | The scorer of that name, else Scorers |
| A benchmark task, a comparison, a new comparison, an experiment | Its list |
| Settings | Settings, else the project's Home for who is not its admin |
| Home's Inbox, Chats or Insights | The project's Inbox, Chats or Insights |
| Home's Overview, or any other page outside a project | The project's Home |

Picking Home follows the same rule: a project's Inbox, Chats or Insights opens Home's, and any other page Home's
Overview. A project being set up opens its setup.

**Filters stay when they mean the same in every project**: a view, a range, dates, a status, a type, a priority, an
order. A workflow, and what Insights filters the runs of it by, stays when the project has that workflow. What names
something of the project left behind is dropped: the text searched, a label, a workflow version, the page number.

**The page opens at once.** When it then finds that the project lacks what was carried over, the parent takes its place,
with no entry of its own in the browser's history. A stage the workflow does not have leaves the dashboard with no panel
open.

Why: a person switches to see the same thing elsewhere, such as one step's cost in two projects, and Home made them find
their way back each time. A version is dropped because its number counts one project's own changes. Filters that would
leave an empty list are dropped because the list would read as the project having nothing.

### Sub-navigation

A tab with several views picks one in its left sidebar, each view with a URL. This holds for Insights, Inbox, Tasks,
Improve and Admin. A segmented control only switches something inside one view, such as a table's split or a chart's
range.

The sidebar holds navigation only and, from 1024 px, does not collapse. Below that the narrow layout applies
([patterns](../design/patterns.md#the-narrow-layout)).

## Keyboard and search

The keyboard is a first-class way to work, as in Linear and Superhuman, kept small:

| Keys | Action |
| --- | --- |
| `g h` | Home |
| `g r`, `g t` | Runs, Tasks of the open project; Projects when none is open |
| `g p` | Open the project switcher |
| `j`, `k`, Enter | Move in any list, open the row |
| `c` | The page's new item: a new task on Tasks, a new chat on Chats |
| `a`, `x` | The open inbox item's primary action, and its Stop ([ui-inbox.md](ui-inbox.md)) |
| `/`, Ctrl+K or ⌘K | The search box |
| `?` | The shortcuts of the page you are on |

- `g` then a letter reaches every page.
- A page's main action has one key, shown on its button.
- One registry drives both the handlers and the `?` sheet, so they never drift apart.
- There is no remapping, and no chord beyond `g`.

**One box searches and commands.** It finds projects, tasks (by title, key or issue number, fuzzy), runs (by id or task)
and settings pages, with recent items first when empty. It also lists the safe actions that apply to what is open, such
as Add instruction.

Search answers fast enough to type through: results come from the task mirror and the database, never from a live read
of the tracker.

**Sync from GitHub** appears when the text names an issue: a full key (`gh:owner/repo#12` or `owner/repo#12`), found or
not yet mirrored, or `12`, `#12` or `repo#12` when exactly one found issue has that number. It re-reads the issue into
the mirror now, without waiting for the next task sync, and opens its page. It only reads the tracker, so it is safe in
the box.

**No dangerous action is ever in the box**, not even behind a form: nothing that starts work (Run now, Mark ready, a run
for a found task), stops it, or answers a gate. Those stay on the page's own buttons and keys.

Why: a stray Enter must never do harm.

The box lists no action or page the viewer's role cannot use.

## Public view

Anyone opens `/projects/<project>/...` of a public project without signing in. `/`, `/chats` and any private or unknown
project send an anonymous visitor to `/login`. What a role may read and do is decided in [access.md](access.md); this is
how the UI shows it.

- A banner on top of every page says "Public view, read only. Sign in to interact."
- Every call to action stays visible but disabled, its tooltip saying this is a public view that cannot be modified.
- Settings, onboarding, the project switcher, notifications and the banner of the project's
  [problems](project-problems.md#the-banner) are absent.
- The Inbox is readable, its answers disabled.
- Chats are readable: the list, a conversation and its panel. No chat is unread, and opening one marks nothing as read.
  The composer and every chat action are disabled.
- Improve's views and pages are readable, every action disabled.
- A run's page shows all it shows a signed-in person: logs, transcripts, prompts, inputs, changed files and the handoff
  note, with their downloads.

A signed-in person sees what their role on the project allows, decided in the same place:

| Role | Sees |
| --- | --- |
| `viewer` | What a visitor does, plus the project switcher and notifications |
| `member` | Every call to action, the Inbox and the project's problems |
| `admin` | Also Settings with its Danger zone, and the admin actions (Resume, Abandon) |

A viewer's banner offers no sign-in: "Read only. You can view this project. Your access comes from GitHub: write access
to the repository lets you act here." A disabled action's tooltip says: "You can view this project, not change it: that
needs write access to the repository on GitHub."

## Frontend tech

The UI is a React single-page app in strict TypeScript, built to static files. It talks to the API over HTTP only, so it
can be hosted on its own, and its API types are generated from the API's OpenAPI schema.

Why not Next.js: there is one API, nothing to index for search engines, and no need for server rendering. Reconsider if
fact gets public pages that search engines should find.

**Live updates** arrive over a server-sent stream of change hints, not data: each names what changed (a run, a step, a
notification, a project, a task) and the page refetches it. [How fresh a page is](#how-fresh-a-page-is) says what
refetches, and when.

`fact dev` serves the UI with a development server that reloads on change; a pinned factory serves a built bundle, which
is never committed. [web-app](../as-built/web-app.md) describes both.

## How fresh a page is

fact is followed, not watched: a run takes minutes to hours, so a page a few seconds behind is as good as a live one.
What a person has open refreshes fast, what surrounds it slowly, and what nobody sees not at all.

| What the page shows | Shows a change within |
| --- | --- |
| The chat or planning session that is open | 2 seconds |
| The run or the task that is open | 5 seconds |
| The inbox, and every count (Inbox, Chats) | 10 seconds |
| Lists: tasks, runs, chats, projects, Home's sections | 30 seconds |
| The Insights numbers, on every Insights page and a project's Home | [The next day](ui-insights.md#computed-once-up-to-yesterday) |

- **What the person does shows at once.** Sending, answering, rescheduling or editing refetches what it changed without
  waiting.
- **A hidden tab fetches nothing**: no refetch on a hint, no poll. A tab is hidden when none of it can be seen (another
  tab in front, a minimized window, a locked phone); a window visible beside another one is not. It remembers which
  hints came, and when it is shown again refetches once what they made stale, or everything it shows if it lost the
  stream meanwhile. Coming back with nothing changed fetches nothing. Notifications on a device are sent by the API, so
  they do not depend on an open tab.
- **A page fetches only what it shows.** A closed menu, panel or tab fetches nothing until it opens, and a list loads a
  page at a time. A count is read as a count, never by loading the list it counts.
- **Hints first, polling last.** A hint refetches a query once per window above, at the window's end, so the last hint
  is never lost. Only what no hint tells is polled, as slowly as the table allows. The lists hints keep fresh are read
  again every 5 minutes at most as a safety net.
- **A step's hint** refetches only its run's reads and what counts or lists chats, and a run's hint only the open task's
  page when the run is of that task.
- There are no event ids and no replay: a client that reconnects refetches what it shows at once.
- The times are constants in one place in the UI's code, not settings: no factory needs its own.

Why: a hint carries no data, so each one costs a read of the database for every open page. With a refetch a second, and
in hidden tabs too, a few forgotten tabs made most of the hosted database's egress, for changes nobody was looking at.

## Still open

- The narrow layout shows what waits in the Inbox across projects only on Home: its header has no inbox icon, and a
  project's bottom bar counts that project alone. Whether the narrow header gets it, in its tight space, is not decided.
