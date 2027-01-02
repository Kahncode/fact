# Generic components

The components any page builds with, one per meaning. Paths are under `web/src/components/`, and all are shown in `web/design/index.html`. Components that show one thing of fact's are in [product components](components-product.md).

If you need a variant, add it to the component, to `index.html` and here. Never write a one-off recipe in a page.

## Components

### Button

`ui/button`. Four levels, plus two special forms:

| Variant | Use | Look |
| --- | --- | --- |
| `default` (primary) | The page's one main action | `primary` fill |
| `secondary` | The usual action | `card` fill, border |
| `tertiary` | A quiet action, such as Mark ready | Sunken fill, border |
| `destructive` | A dangerous action | `destructive` fill |
| `ghost` | Icon-only buttons, nothing else | No border |
| `link` | Inside a sentence | `sage-ink`, underlined on hover |

Sizes are `default` (36 px), `sm` (32), `lg` (40), `icon` (36), `icon-sm` (32) and `icon-xs` (28).

**Every call to action has a fill or a border.** A text-only "Cancel" does not exist: a confirm pair is a secondary Cancel and a primary or destructive action. Only a disabled button loses its border.

A button that calls the API passes `pending`: it is disabled and shows a spinner before its label until the call settles.

A button that changes the project, or opens the form that does, passes `writes`. For a viewer who may only read, it stays visible, disabled, with a tooltip saying why:

- an anonymous visitor of a public project: "This is a public view: it cannot be modified.";
- a signed-in viewer: "You can view this project, not change it: that needs write access to the repository on GitHub."

A switch, select or answer field gets the same through `Writes` (`read-only`).

Hover is a 10% fade on primary and destructive, `accent` on secondary and icon buttons. Focus is a 3 px ring, `ring/50`.

Deleting what cannot be got back confirms first: [Destructive actions](patterns.md#destructive-actions).

### CloseButton and CopyButton

`ui/close-button`, `ui/copy-button`. Closing a panel or a dialog is the close icon alone: a borderless 32 px `ghost` button at the top right of what it closes, with an accessible name and no tooltip.

Copying is the copy icon alone, on the top right of what it copies: every code block (markdown, a tool call's input and result), a step's log and outputs, an agent's answer and a task's description (beside its header). On a text a chat shows, and a code block in a reply, **Full screen** (`fullScreen`) sits after it, in the same style. An answer's JSON view, a tab beside its fields, copies the structured output.

### StatusDot

`ui/status-dot`. `status` is `queued`, `waiting`, `running`, `paused`, `passed` or `failed` (the `Status` type of `web/src/lib/status.ts`). Sizes are 8, 10 and 12 px; `pulse` is for something going on now. `paused` draws the `held` icon in the dot's place, filled, 12 px, in `muted-foreground`: grey, as nobody has to act.

Components take a status, never a `bg-status-*` class string.

### StatusChip

`ui/chip`. A square chip: dot and word. Sizes are `default` and `sm`; `pulse` is for something going on now, such as the agent thinking.

A task's one state uses these tones (`web/src/lib/task-status.ts`, words and tones in `web/src/lib/task-states.ts`):

| States | Tone |
| --- | --- |
| Idea, Planned, Dropped, Closed | `queued` |
| Paused | `queued`, with the `held` icon in place of the dot |
| Planning, Running | `running` |
| Ready, Done | `passed` |
| Needs you, In review | `waiting` |

In the task page's header the state is a `default` chip. In the Tasks tables it is its dot and words with no border, since a table row has its own frame, with its detail line under it.

### Tag

`ui/chip`. A tracker label, or a word that names something: mono, 12 px, square, bordered. `muted` drops its fill and greys its text.

### Kbd

`ui/chip`. A key cap: 4 px corners, a 2 px bottom border, mono.

### FilterChip

`ui/filter-chip`. A filter toggle: square, 32 px, bordered on `card`. Pressed, it is `sage-soft` with a `sage-ink` border. An optional count follows in mono.

### CountBadge

`ui/count-badge`. How many things wait on the person, wherever it is counted (the header's inbox and chats icons, the Inbox tabs, the Chats tabs' Your turn, the narrow layout's bottom bar): the hand-drawn amber blob in `badge-fill` with a mono bold 12 px number. It is 24 px high and as wide as its digits need (`3`, `12`, `99+`). There is no other count mark. On a tab it overhangs the label's line, so a count never makes the header taller than its 96 px.

### Segmented

`ui/segmented`. A switch inside one view (a table's split, a chart's range): one of a few options, the chosen one raised on a sunken track, counts in mono bold. Never a tab's views, which are its `SideNav`. `compact` tightens its choices, for a panel as narrow as the chat list.

### Select

`ui/select`. A native select with fact's own caret. `field` is the field recipe, 32 px, or 36 px with `size="default"`. `ghost` is a quiet control in a toolbar.

### Input, Textarea and Field

`ui/input`, `ui/textarea`, the recipe in `ui/field.ts`. One recipe, filled with `field` (the sunken paper), so a field reads as an inset well on the page, a card, a dialog or a side panel. Filled with `card`, a field in a card or side panel would be only a 1 px border.

- The border is `border-input`, the radius 6 px, the sizes 32 and 36 px; `mono` is for ids.
- Hover darkens the border. Focus lifts the fill to `card`, with the ring.
- `error` gives a `border-status-failed/60` border and an error line under the field.
- `icon` puts a search magnifier inside, at the left.
- `Select`, `Checkbox` and `Radio` share the fill.

`Field` is a label above in the Label style, the field, then a `help` or `error` line. `hideLabel` keeps the label for screen readers alone, for a composer or a toolbar row.

**Limit.** Every text field whose request field has a `maxLength` in `api/openapi.json` shows it one way, with `Field`'s `limit` (`{ value, max }`). `max` is `LIMITS.<schema>.<field>` from the generated `web/src/api/limits.ts` (`pnpm gen:api`), never a number typed in the UI.

- From 90% of the limit, a counter (`3,702 / 4,000`, `text-xs`, tabular, muted) sits at the right of the help line.
- Past it the field is invalid, the error line says `Too long: 4,000 characters at most, this has 4,312.` and the counter turns `status-failed`.
- The form disables its submit and its Enter with `overLimit` until the text is shortened, so the API never refuses it with a 422.
- Nothing is cut: the text stays as typed.

`web/src/api/limits.test.ts` lists every limited request field with the file whose field takes it.

### Checkbox and Radio

`ui/checkbox`. Native inputs, restyled, 16 px. A checkbox has 4 px corners and is `primary` when checked. A radio is a circle, the one round control.

### Switch

`ui/switch`. A native checkbox drawn as a square track, 28×16 px with 4 px corners, `sage` when on, its words on the left. `SwitchTrack` is the track alone, for a menu's row that is itself the control (`menuitemcheckbox`).

### RadioCards

`ui/radio-cards`. One choice among a few, each explained: a subsection heading naming the radio group, then one card per option (`card`, border, 6 px, `px-4 py-3`). Each card has the `Radio` beside its title (medium) over a muted line saying what it means.

The chosen card is `sage-soft` with a `sage-ink` border, as a pressed `FilterChip`. It is used for New project's Tasks and for Connect a runner's Where.

### Heading

`ui/heading`. `level` is `page`, `section`, `subsection` or `label`. This is the only place type sizes for headings live ([Typography](foundations.md#typography)).

### Section

`ui/heading`. A heading with its count, and an optional "all" link or actions. Home's sections build on it.

### Surface

`ui/surface`. The card: flat, bordered, `bg-card`. Padding is `compact` (`p-3`), default (`px-4 py-3`) or `none`. `CARD` and `POPOVER_SURFACE` are its classes for an element that is not a `Surface`.

### DataTable

`data-table`. The only table: row hover, whole-row link, sortable headers, a header tooltip (dotted underline) for a column that needs explaining, group heading rows (a title and its count, or what `groupHeading` gives, which also keeps a group without a row), a total in the last row that never sorts. A selected row is `sage-soft`.

In a row that leads somewhere, the smaller links and buttons inside still work on their own.

**List** (`data-list`). Below `lg`, a table whose columns say where an item shows them is a list, as the [narrow layout](patterns.md#the-narrow-layout) asks. `Column.item` is `"title"` or the column's place on the muted line, `itemCell` what the item shows when not the table's cell, and `itemOnly` a piece the table has no column for. A column without `item` is left out.

- An item is at least 56 px high with 12 px padding: its title whole, `text-sm` and `font-medium`, over one muted 12 px line that wraps. The items share one card, a rule between them, a group's heading row above its own.
- The whole item follows its title's link, and the other links in it work on their own.
- It has no headers, so its page sorts it, in the [filters' sheet](#filters).

A table whose columns say nothing stays a table there, scrolling sideways in its own box.

**Paged.** A list the API pages ends with `LoadMore` (`load-more`): it loads the next page as the list's end nears the window, with a small secondary **Load more** button for the same. Its columns do not sort, since the rows loaded are not the whole list. With groups, `groupPages` gives each its whole count and its own `LoadMore`, in the table and the list alike.

### Filters

`filters` (`FilterSelect`, `FiltersSheet`, `FilterChips`). From `lg` a list's filters are a row of fields above it. Below it they are one **Filters** button with how many are on, in mono, beside the view's button, or beside the title on a page with no sidebar.

- It opens the filters, then the order, in a [Sheet](#sheet), each field the full width. A pick applies at once, to the address and the list; the sheet's main button, **Show results**, closes it. **Clear filters** shows while one is on.
- Those that are on show above the list as pressed `FilterChip`s with the close icon, each removing its own. An order that is not the usual one is a muted line at their right, and counts as no filter.
- The search is not in the sheet: its field is above the list, the full width.

### Callout

`ui/callout`. The one banner, note and error box: an icon, a line, optional actions.

| Tone | Fill | Border | Icon by default |
| --- | --- | --- | --- |
| `neutral` | `card` | `border` | `info` |
| `attention` | `status-waiting` at 15% | at 50% | `error` (a warning triangle) |
| `error` | `status-failed` at 10% | at 40% | `failed` |
| `success` | `status-passed` at 10% | at 40% | `done` |

With `banner` it is page-level: one line, full width, no radius, only a bottom border ([Page banners](components-product.md#page-banners)).

### ActionError

`ui/action-error`. Why an action was refused: one red line (Small, `status-failed`, `role="alert"`) beside its button, never a box. It shows nothing without an error.

- `what` is the action, as "Could not …" goes on: `<ActionError error={drop.error} what="drop the task" />` reads "Could not drop the task: it has a run going." Without it the line is the reason alone, where what was asked is plain, as in the action's own form.
- `className` places it: `basis-full` on a row of its own under a wrapping row of buttons, `lg:text-right` under buttons at the right of a wide page. Inside a `⋯` sheet, which closes on the pick, it sits in `OutsideSheet`.
- A page or a section that could not load is [`ErrorState`](patterns.md#error) instead.

### FoldedCard

`ui/folded-card`. A closed card for what is read less often on a long page of the [narrow layout](patterns.md#the-narrow-layout), such as an Inbox item's Runs and Details. Its 44 px row has the title, its one number or few words at the right, and a chevron; opened, its content is under a rule. With `open` it starts opened, for what is read first, such as a run's handoff note.

### Popover

`ui/popover`. The floating surface under its trigger, or above it (`side="top"`) for a control docked at the bottom, as the composer's model picker: `shadow-popover`, 6 px radius, 4 px inner padding, the dropdown layer, Escape and outside click to close, focus handling.

### Popover's row

A row in a popover is `px-2 py-1.5`; the hovered row is `accent`.

One list is not a `Popover`: a combobox's results (the command box), whose focus stays in its field while the arrows move the active option. It takes the same surface (`POPOVER_SURFACE`) and the same row, on the dropdown layer (z 30) under its field.

### Menu

`ui/menu` (`MenuItem`, `MenuGroupTitle`, `MenuSeparator`, `MenuFooter`), inside a `Popover`. There are four shapes:

- the select's list: the selected row ticked;
- an action menu: icon, label, key hint, group titles, a separator before the destructive item. The `⋯` of a page, a card or the composer (`MoreActions`, `web/src/components/header-actions.tsx`) looks the same, 224 px wide, and is a [Sheet](#sheet) below `lg`: every `Button` in it is a row. When one is used is in [Actions](patterns.md#actions);
- a switcher: search field, list, a footer action;
- a multi-select: checkbox rows, Clear and a count.

### Dialog

`ui/dialog`. Modal, with `shadow-modal` and `p-6`, on the modal layer over a backdrop. Its title is a Section heading with the close button at its right. Escape, an outside click and [Back](../as-built/web-app.md#back-closes-what-covers-the-page) close it. It is drawn at the document's end (a portal), so it shows whatever holds the button that opened it, a closed sheet included.

`size="full"` takes the whole window, on a phone too, for a [chat's file](components-product.md#chat-file): a bar on `card` that stays in view holds the button back to what it covers (`back`), its title and its `actions`, and its content has the rest.

### Sheet

`ui/sheet` (`Sheet`, `SheetItem`, `SheetTitle`, `SheetSeparator`). The bottom sheet of the [narrow layout](patterns.md#the-narrow-layout): below `lg` a menu the shell opens in a `Popover` opens in it instead (the project switcher, the avatar's menu, More), and so do a sidebar's views, a page's other actions, and an open step's tabs, attempts and downloads.

- It rises from the bottom edge, the full width, at most 85% of the window high: the popover fill, a top border, 6 px radius on its top corners, `shadow-modal`, 8 px padding and the phone's bottom safe area under its last row.
- Modal, on the modal layer over the dialog's backdrop. Escape, a tap on the backdrop and [Back](../as-built/web-app.md#back-closes-what-covers-the-page) close it. The focus goes to its current row, else its first, stays inside while it is open, and goes back to what opened it, unless the row picked moved it on (a form, a dialog).
- A row (`SheetItem`, or a link with `SHEET_ROW`) is 44 px: its icon, its label, a mono count or a control at its right. The current one is `sage-soft` with `font-medium` and `aria-current`; a group's title (`SheetTitle`) is in the Label style. A menu's own rows (`MenuItem`) grow to 44 px inside it.
- Picking a row closes it.

Five variants: the [filters](#filters) of a list, a menu (Go to, the account's, a transcript's downloads), a list of tabs (More, a step's output), a choice of view (a sidebar's, [SideNav](#sidenav), or a step's attempts), a page's or a card's other actions (`MoreActions`, `web/src/components/header-actions.tsx`), where every `Button` is a row and the destructive one comes last, apart under a rule. The actions' sheet, like their menu, stays mounted while closed, so an action's confirmation outlives the pick; that confirmation keeps a dialog's buttons, and an action's error shows in the header beside `⋯`, never in what closed.

### Tooltip

`ui/tooltip`. The one tooltip, on hover and focus: the popover surface, the Small style (12 px), at most 288 px wide, no arrow, radius 6 px, `shadow-popover`. With `opensOnTap`, a tap opens it too: why a button is off, on a narrow window, where nothing hovers. It opens after a quarter of a second, or after `delay` where it would cover what pointing brings out (the run graph).

`ChartTooltip` is the same surface with a title and series rows (swatch, name, mono value), placed by the chart.

### CompactNumber

`compact-number`. A token count, a turn count or an aggregate figure shows from 1,000 as `1.2K`, `3.4M`, `5.6B`, and a cost from $1,000 as `$1.2K`, with the exact value in a `Tooltip` on a focusable `TooltipTarget`. Below 1,000 it is the exact text alone, except a cost above 0 and under a cent, which reads `<$0.01`; 0 stays `$0.00`. In a card or a row that is one link, `inLink` leaves out the tab stop, since a link holds no other: the tooltip then opens on hover alone.

It is used on Insights, Home, the projects table, a run's usage tables, the step panel and the answer card (`formatCompact`, `formatCompactUsd` in `web/src/lib/format.ts`).

### ContentTabs

`ui/content-tabs`. The tabs inside a panel (a step's Prompt, Inputs, Instructions, Transcript, Log): square 6 px buttons on an underline rule, the selected one on the `secondary` fill. Not the project tabs.

### SideNav

`ui/side-nav`. A tab's left sidebar that picks its view, and the one way a tab with several views picks one (Insights, Inbox, Tasks, Improve, Admin's pages). It is 13rem wide (`w-52`), not collapsible, navigation only. Where it sits is in [Layout](foundations.md#layout).

- A group has a title in the Label style, with a down chevron, and its items indented on a left rule. A group without a title lists its items at the top level.
- An item is a link, since a pick is a URL, usually a search parameter. It is 32 px: an icon, its label, an optional mono bold count at the right, optional sub-items indented the same way.
- Hover is `paper-sunken`. The current item is `sage-soft` with `font-medium` and `aria-current="page"`; the caller says which is current, not the router's match.

The Inbox, a project's and Home's, puts its controls there (Show, Sort by, Include), which change the list in place, in the URL beside the opened item. An item can then be a button, `aria-pressed` when current and styled as a current link, or a row with its label and a `Switch` at its right.

Below `lg` a page's sidebar (`Page`'s or `WithSidebar`'s `sidebar`) is one secondary button under the title, 44 px high: the current view's icon, label and count, and the picker chevron. It opens the same groups in a [Sheet](#sheet), each row 44 px, and picking a view closes it; a switch row leaves it open.

### StatTile and StatTiles

`ui/stat-tile`, `insights/stat-tiles`. A headline number: its label (Label style), its value (Stat style), and a note (Small; `status-passed` or `status-failed` for a change).

A page shows tiles only through `StatTiles`, a row of them. `layout="page"` puts six, three or two in a row. `layout="panel"`, for a narrow side panel, puts four or two, with the value at 18 px (`size="sm"`). `StatTile` takes no `className`, so no page restyles a tile.

A tile with runs behind it (`drill`: Insights' Runs, Needed a human, Auto merged) is a link over its whole card, its border `sage-ink` on hover, the focus ring around the card.

A label that needs explaining takes a `hint`: a dotted underline, its tooltip on hover and focus.

### Meter

`ui/meter`. How much of a limit is used, such as the daily budget: a thin `sage` bar on a sunken track, `status-failed` once the limit is reached. The words above it say the numbers; the bar never stands alone.

### KeyValue

`ui/key-value`. A list of facts, such as the task sidebar: a group title (Label style), then rows with the muted key left and the mono value right.

### Disclosure

A `details` line in mono 12 px, such as the transcript's "Worked 7 s · ran 2 commands". Open, it gets the card fill and a border.

### PanelHandle

`ui/panel-handle`, its width from `web/src/lib/use-panel-width.ts`. The splitter on a side panel's inner edge (the run page's step panel, Insights' stage panel, the chat list, a chat's plan): a 1 px `line` in a 6 px grip, 2 px `sage` on hover and focus.

It is dragged, or moved 32 px by the arrow keys. The width stays within the panel's bounds and is remembered in the browser per sort of panel.

### HeightHandle

`ui/height-handle`. Resizes a field docked at the window's bottom, which grows upwards: its whole top edge, with a grip of two diagonal lines in its top right corner.

It is dragged, moved with the up and down arrows, or double-clicked to fit the text again. Any other `Textarea` keeps the browser's own grip.

### State components

`states`: `Loading`, `Empty`, `NoMatch`, `ErrorState`, `Refreshing`, `RefreshFailed`, `LiveQuery`. How each looks and when it shows is in [Shared patterns](patterns.md#shared-patterns).

### PencilImage

`pencil-image`. A generated pencil image drawn from its two masks in `ink` and `sage`. Its rules are in [pencil images](pencil-images.md#pencilimage).
