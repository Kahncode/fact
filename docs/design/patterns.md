# Design patterns

Rules that span components: the look and feel, and how pages share loading, empty and error states, text, numbers,
destructive actions and charts. The tokens are in [foundations](foundations.md), each component in
[components](components.md).

## Look and feel

fact looks light, warm and personal, not enterprise: calm, slightly hippie, with hand-drawn cyberpunk touches in the
spirit of the logo (a pencil-sketched cyborg profile on a sage disc). Not overdone: data stays crisp and readable.

The palette comes from the logo: warm paper, a sage accent, graphite ink for text and lines.

Fraunces sets headings, DM Sans text, and JetBrains Mono keys, ids and numbers: bold mono numbers contrast with the
serif. Corners are 6 px.

Hand-drawn touches go only on interface elements: the circled active tab, the inbox badge, heading underlines, the empty
states' sketches. Never on the workflow graph, whose lines stay clean.

It is not nerdy: no bracketed captions, no terminal styling.

A status is a square chip (a dot in its tone, and its word), the same for a run, a task and a project. A label is a
square monospace tag. Controls are square too: there are no pills.

The UX references are other software factories (Warp Factories, Factory), Linear for density and keyboard use, and
GitHub Actions for the run graph.

## Shared patterns

### Loading

One pattern shows a read in flight (`Loading`, `web/src/components/states.tsx`): a sage ring with the read's own label,
centred where the content will be, never a left-aligned line. The ring is `border-sage-soft` with `border-t-primary`,
and spins only under `motion-safe`.

| Size | When | Look |
| --- | --- | --- |
| `section` (default) | Inside a page that keeps its heading and chrome | 20 px ring, muted label, 128 px reserved. |
| `page` | It is the whole page | 36 px ring, label in the heading font, at least half the viewport, a little above centre. |

**Loading outside reads.** A page that reads from outside (the tracker, GitHub) shows what fact already has at once,
such as the mirror's copy of a task, and refreshes it in the background with a small note. Never a blocking spinner when
something is known.

- `Refreshing` is that note: a small pulsing dot beside a heading, with where it reads from.
- `RefreshFailed` is a small error callout: fact's last copy stays, with a retry.
- `LiveQuery` is the whole pattern for such a read, and takes the same `size` as `Loading`.

### Empty

An empty state (`Empty`) has three parts: its sketch (one per [meaning](pencil-images.md#sketches)), its title (what is
empty, in the heading font), and one short line under it. Only the `small` size may leave the line out.

The line is a few words in the [voice](../brand/voice.md), never an explanation: "You're free!", "What's next?".

| Size | When | Look |
| --- | --- | --- |
| `page` | It is the whole content of a page or tab: the list it would hold is all there is | Centred in at least half the viewport, title `text-2xl`. |
| `section` | A panel, or a main section within a page that shows something else | At least 256 px high, title `text-lg`. |
| `small` | A list or table among several on a page: a run's steps, Home's Recently finished | At least 128 px high, as a loading section, title `text-base`. |

`size` is required, so each use chooses one.

Before you add or change an empty state, check each of these:

- **Size.** If nothing else is left on the page but its title, its actions and its sidebar, pass `size="page"`. A tab's
  view beside a `SideNav` (Improve's lists) is a page, not a section.
- **Component.** Use `Empty`, never a centred block, a sketch placed by hand or a grey line of text in place of a list
  or table. A plain line stays only where there is no list to fill a section: a missing value ("No description."), a
  menu or popover, a chart's tooltip, or a log.
- **A part among several.** A group of a list or a part of a card with nothing in it is left out, heading included (the
  Queue's groups, on Tasks and on Home). Only when all are empty does one `Empty` take their place.
- **Title.** The title of an empty list is plural, without a full stop: "No runs yet", "No experiments yet".
- **Sketch.** Reuse the one whose [meaning](pencil-images.md#sketches) fits, and add the new use to that table.
- **Neighbours.** Open the same state on another list page (Runs, Tasks) and compare: they must look alike.

A list a filter emptied gets one quiet line with Clear filters (`NoMatch`), never a sketch, so a miss never reads as a
real empty state. Chats' Your turn leaves Clear filters out, because All is in the switch right above it.

### Error

Both say what failed, then the API's reason:

- **A page or a section that could not load** is `ErrorState`: an error callout, with Try again (secondary, small,
  `retry`).
- **An action that was refused** is [`ActionError`](components.md#actionerror): a red line beside its button, never a
  callout.

### Times

- A time shows relative, with the exact time on hover.
- Times are stored and sent as UTC with an explicit zone, and shown in the browser's local zone.

### Money

Amounts are in USD with 2 decimals. From $1,000 an aggregate shows compact
([CompactNumber](components.md#compactnumber)).

## UI rules

### Use the screen, keep text readable

The UI is designed for a 16:9 desktop window, about 1280 px wide and up. Pages are centred and at most 1280 px wide,
because the full width of a 1920 px window spreads a page too thin.

Within that, width goes to panes side by side, each about a readable page wide, never to longer lines. Prose
(descriptions, questions, transcripts, markdown) is capped at about 72 characters a line.

Tables fill their column, so the tables of one page line up. The graph and charts take the width they need. A page with
little to show stays narrow and centred. How panes move on a smaller window is in [Layout](foundations.md#layout).

### Desktop first, good on a phone

The desktop is the control plane, and a phone is where a person follows and unblocks the factory during the day. So two
levels of care:

- **Daily pages** are designed for a phone as much as for a desktop: Home, Inbox, Chats, Tasks, a task, Runs, a run,
  Projects.
- **Insights, Improve, Settings and Admin** get the same header, navigation and view picker, and nothing more. A chart
  or a table there may scroll inside its own box.

No page ever scrolls sideways as a whole.

### The narrow layout

Below 1024 px (`lg`) every page takes one narrow layout, phone and small tablet alike. Why one: the sidebars already
have no room there, and a second layout would be built and checked twice.

Why a bottom bar and not a menu behind an icon: going between Inbox, Chats and Tasks is most of what a person does on a
phone, so each is one tap, under the thumb.

- **One pane at a time.** A list and its detail never share the screen: the detail opens in the list's place, full
  screen, with Back to the list as it was. Nothing opens by itself.
- **A table is a list.** Each row becomes an item: its title, then one muted line with its status, key and figures (a
  task's priority and runs, a run's time and cost). What the line leaves out, such as a task's type, stays in the
  filters and on its page. The whole item is the link. The projects are the exception: their rows have the three lines
  of Home's cards ([what a project shows](../spec/ui-home.md#what-a-project-shows)). A page with more than two filters,
  or whose table has an order to pick, puts them behind one **Filters** button that says how many are on
  ([Filters](components.md#filters)).
- **The header is one row**, about 56 px: the logo, which opens Home, then the project switcher with the page's name
  under it, the search icon, the chats icon with its count and the avatar. The chats icon opens [a chat about the
  page](../spec/ui-chats.md#a-chat-over-any-page), outside a project Home's Chats, and is not on the Chats pages. The
  bar stays on a detail page, and is hidden in an open chat and an open step. On a detail page, Back takes the logo's
  place and the name is the list it goes back to; an open chat shows its own title there, its project, state and cost
  under it, and New chat in the chats icon's place.
- **A bottom bar holds the tabs**: in a project Home, Inbox, Chats, Tasks and **More**, which opens Runs, Insights,
  Improve and Settings; on Home its three tabs. Inbox and Chats keep their counts.
- **What is yours is behind the avatar**, never in More: the notifications switch, API tokens, Admin, the theme, Sign
  out and fact's version.
- **A menu is a bottom sheet.** The project switcher, More, the avatar's menu, a page's filters and an action's form
  open from the bottom edge.
- **A tab's left sidebar is one button** under the page's title, with the current view and its count (`Queue ▾`). It
  opens the sidebar's content in a sheet, the Inbox's sort and Resolved switch included. The Inbox has a search button
  beside it, which opens the search field under both.
- **Actions sit under the title**: the main one, then `⋯` with the others, the destructive one last and apart.
- **A long page folds**: what a person reads less often is a closed card with its name and its one number (a run's
  Usage, Previous runs and Details).
- **No keyboard hints**, and nothing fixed over the content but, for seconds, the [cards of the chats that are
  ready](components-product.md#readycards).

### Tracker-agnostic

The UX is the same whatever task tracker a project uses. fact shows and acts on only what the factory itself controls
(its labels, state, queue, runs, outputs), and sends people to the tracker for everything else.

Never build on one tracker's features. The UI says "task tracker", not "GitHub issue".

### Never infer a task body's structure

Bodies differ between projects: show the description whole, and never extract sections from it, acceptance criteria
included. Show only what is explicit and fact's own.

### Task links

Every reference to a task links to fact's own task page, with a small badge beside it that opens the task in the
tracker. A PR shows as a small state-coloured icon with its number, as a tracker shows a linked PR, never as a heavy
button. Both are shared components ([TaskLink and PullRequestLink](components-product.md#tasklink-and-pullrequestlink)).

A web address in any text fact shows (a message, a question, a note, a transcript) is a link that opens in a new tab.

### Tables

Every table is [DataTable](components.md#datatable): rows hover, a row that leads somewhere is clickable anywhere,
columns sort unless the list loads a page at a time. Below `lg` the tables of tasks, runs and projects are lists ([The
narrow layout](#the-narrow-layout)).

A column whose meaning is not obvious explains itself once, in a tooltip on its header (dotted underline), never in
every row. A total sits in a last row that never sorts.

### Words for numbers

- "Total" is a sum. "Avg" or "Average" is total ÷ count: "Total cost", "Avg cost per run".
- Never "mean", and never a bare "cost per run".

### Tooltips

Something that needs explaining is explained in the one [Tooltip](components.md#tooltip), on hover and focus. Never use
a native `title` to explain something.

### Icon-only buttons

Closing a panel or a dialog is the close icon alone. Copying is the copy icon alone, on the top right of what it copies
([CloseButton and CopyButton](components.md#closebutton-and-copybutton)). What each icon means is in
[Icons](foundations.md#icons).

### Danger zone

Rare, critical settings, pausing the project among them, sit in a red Danger zone at the end of Settings, as GitHub's.
Admin's, which halts the factory and stops its runs, is a page of its own with the same frame
([DangerSection](components-product.md#dangersection)).

## Actions

Every call to action has a fill or a border, and its icon. A page has one primary button in view: its main action. The
Chats page has two, as its list and its open chat each have their own: New chat, and the chat's Send or what takes its
place.

**No action nobody asked for.** A button, a link styled as one or a menu row is added only when the person asked for it
or the spec names it. An action that would only be handy is proposed to the person, never built. Why: each one was
reasonable alone, and together they crowded the pages.

**At most two buttons in view** at the top right of a page, on a card and in any other row of actions. The rest go in
`⋯` (`MoreActions`), the destructive one last.

- The main action comes first, then the one other people use most (`second` of `HeaderActions`). When unsure, an action
  goes in `⋯`.
- A rare action is in `⋯` even when it is the only one: Add to benchmarks, always.
- With two actions in all, both stay in view, a destructive one included (Add instruction and Stop).
- A split button counts as one. A setting, such as the chat's model picker, is not an action.
- Two exceptions: a choice keeps every answer in view beside Chat (Approve, Decline), and the composer keeps Send and
  the session's commit.

Starting work, stopping a run and answering a gate are buttons only. The command box never offers them.

An action a viewer may not take stays visible, disabled, with a tooltip saying why ([Button](components.md#button),
`writes`).

### Destructive actions

An action that deletes what cannot be got back (Discard a planning draft, an answer on a held task's card while its chat
holds a plan) asks to confirm through `ConfirmDialog` (`web/src/components/ui/confirm-dialog.tsx`). It holds:

- the question, as its title;
- what it deletes, and what stays;
- a secondary Cancel and a destructive button naming the action, never OK.

An action that takes a form of its own keeps that form instead: Stop run's reason, Drop's optional note, the Danger
zone's typed name. Nothing else confirms, but Stop comparison: it deletes nothing, and ends many runs at once.

## Charts

Charts use the `chart-*` tokens, one hue per series, with a legend carrying each series' total and a tooltip
(`ChartTooltip`). A series below 3:1 contrast is never shown without both. There is no table view.

Charts take no hand-drawn touch.

### Links from a chart

A count with runs behind it links to Runs filtered to it (`DrillLink`). Both of these are links:

- a bar's segment or a day's column (`MarkLink`, a transparent link laid over the image);
- its legend entry (`LegendLink`).

Each has the pointer, the 3 px `ring/50` focus ring and Enter. The tooltip's last line says what a click opens ("Click:
open these runs").

Human actions per day, tokens, the stage graph's nodes and a version's row never link to Runs this way.
