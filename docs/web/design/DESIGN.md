# Web app design system

The rules for how the web app (`web/`) looks. Read this before you design, plan or change any UI; follow it over what a page happens to do today. See it rendered, light and dark side by side, in `web/design/index.html` (open it from the disk). Its tokens and that page live next to the code that builds from them, as `docs/` is inert.

| File | What it is |
| --- | --- |
| `DESIGN.md` | This file: the rules, for agents and people. |
| `web/design/tokens.json` | Every token, light and dark. The source of truth for the design. |
| `web/design/index.html` | The preview: every token and component in both themes, with measured contrast. Self-contained; the token CSS inside is generated. |
| `scripts/design_system.py` | `uv run python scripts/design_system.py` writes the token block (both themes) from `tokens.json` into `web/design/index.html` and into the app's `web/src/styles/index.css`; `--check` fails when either is stale (CI runs it through `scripts/tests/test_design_system.py`). |
| `scripts/site_tokens.py` | `uv run python scripts/site_tokens.py` writes the site's `site/src/styles/tokens.css` from `tokens.json` (light only); `--check` fails when it is stale (CI's `site` job). |

Scope: the web app. The site (`site/`, `docs/spec/20-site.md`) shares these tokens and components and adds its own flair, in `site/DESIGN.md`. The brand (voice, personality, palette origin) is `docs/brand/`; the product's look and feel decision is `docs/spec/11-ui-and-notifications.md` (Look and feel, UI rules). Where this file and the spec disagree on how it looks, change this file or the spec on purpose, not by drift.

**Changing it:** edit `tokens.json` (never the generated block of `index.css`), run `scripts/design_system.py` and `scripts/site_tokens.py`, look at `web/design/index.html` in both themes. A new component or variant is added to `web/design/index.html` in the same change as the code.

## Principles

1. **Paper, sage, ink.** One warm neutral family and one accent. Colour carries meaning (status, PR state, chart series) and nothing else. Never a Tailwind palette colour (`bg-red-500`) or a raw hex in a component.
2. **Calm, hand-made, crisp data.** A coffee shop, not a tech app (brand book). The pencil touches only the active tab's loop, the inbox badge blob, heading underlines and the empty states' sketches. Never on data, tables, charts or the workflow graph.
3. **One component per meaning.** A heading, a field, a banner, a status dot is the same component on every page. If you need a variant, add it to the component and to `index.html`; do not write a one-off recipe in a page.
4. **Desktop first, phone usable.** 16:9 desktop window, 1280 px pages; what answers or unblocks (inbox, gates, run header, stop, instruction) works on a phone.
5. **Dark is the same room with the lights down.** Same hues, lightness inverted, never pure black, never a different personality.

## Colour

Tokens are CSS variables on `:root` (light) and `[data-theme="dark"]`, generated from `tokens.json` into `web/src/styles/index.css` by `scripts/design_system.py` and exposed to Tailwind through `@theme inline` (`bg-field`, `bg-badge-fill`, `text-destructive-foreground`, `shadow-popover`, …). Use the **semantic** names in components (`bg-card`, `text-muted-foreground`, `border-border`, `bg-primary`) and the **brand** names where they read better (`bg-paper-sunken`, `text-ink-muted`, `text-sage-ink`).

| Token | Light | Dark | Use |
| --- | --- | --- | --- |
| `paper` (`background`) | `#f0ece1` | `#1d1c19` | Page. |
| `paper-raised` (`card`, `popover`) | `#f8f6ef` | `#272622` | Cards, tables, fields, popovers. In dark this lighter paper, not the shadow, is what lifts a surface. |
| `paper-sunken` (`muted`, `secondary`, `accent`) | `#e6e1d3` | `#161512` | Tracks (segmented control), wells, hover fill. |
| `sage` (`primary`, `ring`) | `#5a7560` | `#86a28b` | Accent **fill**: primary button, focus ring, hand-drawn loop. Never small text. |
| `sage-ink` | `#4f6553` | `#a9c5ae` | Accent **text and lines**: links, active icon, taken graph edges. |
| `sage-soft` | `#dfe7dc` | `#2b372e` | A selected row. |
| `ink` (`foreground`) | `#2f2e2b` | `#ece7da` | Text. |
| `ink-muted` (`muted-foreground`) | `#66625b` | `#a49e91` | Secondary text. |
| `line` (`border`, `input`) | `#d5cebf` | `#3c3a34` | Every border. |
| `field` | `paper-sunken` | `paper-sunken` | A field's fill (see Components, Fields). |
| `badge-fill` | `status-waiting` | amber at 38% over `paper` | The inbox badge's blob; full amber glares on charcoal. |
| `destructive-foreground` | `#ffffff` | `paper` | Text on a destructive fill (never `text-white`). |

**Status** (a run, step, task or project), each differing in lightness as well as hue: `status-queued` (also not started, skipped, stopped), `status-waiting` (also anything that needs a person), `status-running`, `status-passed`, `status-failed` (also errors and destructive). A status dot is never the only carrier: pair it with its word or a tooltip. In dark the lightness spread is narrower, so hue plus the word carry it.
**Pull requests:** `pr-open`, `pr-merged`, `pr-closed`. **Charts:** `chart-*` (one hue per series; below 3:1 contrast a chart needs a legend with totals and a tooltip). **Run graph:** `graph-dot`, `graph-taken`, `graph-untaken` on a `paper-raised` canvas. **Logs:** 16 ANSI colours (`tokens.json` `color.ansi`).

Tints: a callout's fill is its status colour at 10–15% over the surface (`bg-status-waiting/15`), its border at 40–50%. Same formula in both themes.

**Contrast rules:** text 4.5:1, large text and meaningful UI marks 3:1; `index.html` computes them from the live tokens. Every pair in both themes passes.

### Notes on the values

- `sage` is `#5a7560`: darkened so text on the primary button reads 4.68:1. `sage` and `sage-ink` are close in lightness; they are told apart by use (a fill, or a text colour; never small text in `sage`). The logomark's disc takes this token at render time (its masks, below), so it always matches.
- `ink-muted` is `#66625b`: muted text and placeholders on the sunken paper read 4.64:1 (5.61:1 on a card).

## Typography

Fraunces (headings), DM Sans (text), JetBrains Mono (keys, ids, SHAs, numbers, tags, logs), self-hosted variable fonts. Eight styles carry the app (tooltips use Small):

| Style | Size / line | Font, weight | Tailwind | Use |
| --- | --- | --- | --- | --- |
| Page title | 30 / 36 | Fraunces 600 | `text-3xl font-semibold` | The page's `h1`, once. |
| Section | 18 / 28 | Fraunces 600 | `text-lg font-semibold` | `h2`: a page's sections, a panel's or dialog's title. |
| Subsection | 16 / 24 | Fraunces 600 | `text-base font-semibold` | `h3`. |
| Body | 14 / 20 | DM Sans 400 | `text-sm` | Everything else. |
| Label | 12 / 16 | DM Sans 500, muted | `text-xs font-medium text-muted-foreground` | Field labels, sidebar group titles, column headers. |
| Small | 12 / 16 | DM Sans 400 | `text-xs` | Captions, timestamps, hints. |
| Stat | 24 / 32 | JetBrains Mono 700 | `font-mono text-2xl font-bold` | A headline number (Insights' stat tiles). |
| Mono | 12–14 | JetBrains Mono, 700 for numbers | `font-mono` | Keys, ids, counts. |

A heading is a **level**, not a size: use the level's component and never put `text-xl` (retired) or `font-heading text-lg` on an `h2` by hand. A section's count is mono bold beside the title (`Needs you 3`). Prose is capped at 72 characters (`.reading`). Words for numbers follow the spec (Total, Avg).

## Shape, elevation, space

- **Radius:** one, 6 px (`rounded-md`; `sm`, `lg`, `xl` map to the same). **No pills.** Nothing is `rounded-full` but a status dot, an avatar and a radio button: every chip, badge, count, filter chip and switch is a square-cornered mark (6 px; 4 px, `rounded-xs` (token `radius.mark`), for marks inside a control such as a checkbox, a switch and its knob, a key cap or the segmented control's chosen segment). No `rounded`, no `rounded-[…]`.
- **Elevation:** a surface is flat and bordered. `shadow-sm` only for a small raised thing inside a surface (the selected segment, a graph node); `shadow-popover` for tooltips, menus, dropdowns and controls floating over a canvas; `shadow-modal` for dialogs and the step panel's sheet. Tailwind's other shadows are switched off (`--shadow-*: initial`). Shadows are tokens (deeper in dark), never an inline `rgba`.
- **Space:** 4 px scale: `0.5 1 1.5 2 3 4 6 8` (2, 4, 6, 8, 12, 16, 24, 32 px); no `5`, `7`, `10+` steps. Icon and label `gap-2` (`gap-1.5` in a small chip); cards or rows in a group `gap-3`; a page's sections `gap-6`. Surface padding: compact `p-3`, default `px-4 py-3`, dialog `p-6`. Page padding `px-4 sm:px-6`, `py-6 sm:py-8`.
- **Control heights:** 32 px (`h-8`: filters, toolbars, dense forms), 36 px (`h-9`: a form's field, a button), 40 px (`h-10`: a page's one big action). Icons 16 px beside a label, 20 px as a row's notification type icon.
- **Icons:** every call to action has its icon, one per meaning, named in `web/src/lib/icons.ts`. **`done`** (CircleCheck) is every action that finishes something (Done on a held task, Commit plan) and a finished run's status; `held` (Pause) every pause; `delete` (Trash) every discard or delete; `ai` every start of a planning session (Plan, Resume planning, Continue); `send` (SendHorizontal) sends a message.
- **Layers (z-index):** sticky 20, dropdown 30, side panel 40, modal 50, tooltip 60.
- **Motion:** colour changes 150 ms (`transition-colors`); the step panel opens in 280 ms and closes in 220 ms; nothing else animates but the spinner (a button's pending icon, the `Loading` ring) and `Refreshing`'s pulsing dot. `prefers-reduced-motion` turns all off.

## Layout

Pages are centred in `Page` (`web/src/components/page.tsx`): `wide` 1280 px (data pages, pane layouts), `narrow` 896 px (a page with little to show). Width goes to panes side by side (list and detail, main column and sidebar, graph and step panel), never to longer lines. A tab's left sidebar (`SideNav`) sits beside the title and content inside the same 1280 px; the graph and the step panel share what remains. Below 1280 px a sidebar moves under its main column and the step panel becomes a sheet; the Inbox's list and item pane stay side by side. A project's Inbox tab is one grid of its sidebar (13rem), a clamped list column and the item pane, the sidebar and the pane sticky; Home's inbox keeps its controls above the list. The planning page is the conversation column beside a 400 px plan panel, the two filling the viewport under the header (`calc(100vh - 250px)`, at least 560 px) so each scrolls on its own, the composer docked under the conversation; below `lg` they stack. One table per page fills its column so tables line up.

## Components

Each row: the component (existing one in `web/src/components/`, or **new** if it is to be made), its rule. All are shown in `index.html`.

| Component | Rule |
| --- | --- |
| `Button` (`ui/button`) | Four levels: **primary** `default` (the page's one main action), `secondary` (the usual action: `card` fill, border), `tertiary` (a quiet action such as Mark ready: sunken fill, border) and `destructive`; plus `ghost` (icon-only buttons, nothing else) and `link` (inside a sentence). Sizes `sm lg icon icon-sm icon-xs` (28 px). **Every call to action has a fill or a border**: a text-only "Cancel" does not exist (a confirm pair is secondary Cancel and a primary or destructive action; only a disabled button loses its border). A button that calls the API passes `pending`. A button that changes the project (or opens the form that does) passes `writes`: for a `read` viewer it stays visible, disabled, with a tooltip saying why (an anonymous visitor of a public project: "This is a public view: it cannot be modified."; a signed-in viewer: "You can view this project, not change it: that needs write access to its repository on GitHub."); a switch, select or answer field gets the same through `Writes` (`components/read-only`). Hover: 10% fade on primary and destructive, `accent` on secondary and icon buttons. Focus: 3 px ring, `ring/50`. Starting work, stopping a run and answering a gate are buttons only; the command box never offers them. **Destructive actions** (decided 3 Dec 2026): an action that deletes what cannot be got back (Discard a planning draft) asks to confirm through `ConfirmDialog` (`ui/confirm-dialog`: the question, what it deletes and what stays, a secondary Cancel and a destructive button naming the action, never OK); actions that take their own form keep it (Stop run's reason, the Danger zone's typed name), and nothing else confirms. |
| `StatusChip` / `Tag` / `Kbd` (`ui/chip`) | A square chip: dot and word (`status`, `default`, `sm`; `pulse` while it is going on now, such as the planner thinking). A task's one state (`web/src/lib/task-status.ts`, its words and tones in `web/src/lib/task-states.ts`: Idea and Planned `queued`, Planning and Running `running`, Ready and Done `passed`, Needs you and In review `waiting`, Closed `queued`) is a `StatusChip` (`default`) in the task page's header; in the Tasks tables it is its dot and words with no border (a table row has its own frame; 3 Dec 2026), its detail line under it. A tag names a tracker label, mono. `Kbd` is a key cap (4 px, a 2 px bottom border, mono). No pills. |
| `FilterChip` (`ui/filter-chip`) | A filter toggle: square 32 px, border on `card`, pressed `sage-soft` with a `sage-ink` border, an optional mono count. |
| `CountBadge` (`ui/count-badge`; the inbox badge) | The hand-drawn amber blob with a mono bold 12 px number: 24 px high, as wide as its digits need (`3`, `12`, `99+`), `badge-fill`. |
| `StatusDot` (`ui/status-dot`) | `status="queued\|waiting\|running\|passed\|failed"` (the `Status` type of `lib/status.ts`), sizes 8, 10, 12, `pulse` for something going on now. Components take a status, never a `bg-status-*` class string. |
| `SetupChecklist` (`repository-setup/setup-checklist`) | One repository's setup checks, advice only (`12-integrations.md`, Repository setup): a row per check with a small `StatusChip` (Passed `passed`, Advice `waiting`, Unknown `queued`; never failed), its title, message and the GitHub page to change it on. The only action a row carries is fact's own Sync labels (secondary, small, `writes`) on the labels row. Settings shows one section per repository; the onboarding view shows it under the current stage. |
| `Segmented` (`ui/segmented`) | One of a few views, the chosen one raised on a sunken track; count in mono bold. |
| `Select` (`ui/select`) | Native select with our caret; `field` (the field recipe, 32 px, `size="default"` 36 px) and `ghost`. |
| `Input`, `Textarea`, `Field` (`ui/input`, `ui/textarea`; the recipe in `ui/field.ts`) | One field recipe, filled with `field` (the sunken paper) so it reads as an inset well on the page, a card, a dialog or a side panel; a `card` fill would leave a field in a card or side panel only a 1 px border. `border-input`, 6 px, sizes 32 and 36, `mono` for ids; hover darkens the border, focus lifts the fill to `card` with the ring; `error` is `border-status-failed/60` with a `help err` line. `Select`, `Checkbox` and `Radio` share the fill. A label above is the Label style (`Field`: label, field, then a `help` or `error` line); `icon` puts a search magnifier inside at the left. |
| `Checkbox`, `Radio`, `Switch` (`ui/checkbox`, `ui/switch`) | Native inputs, restyled: a 16 px checkbox (4 px corners, `primary` when checked), a radio (a circle: the one round control), a square switch (28×16, 4 px corners, `sage` when on) with its words on the left. |
| `DataTable` (`data-table`) | The only table: row hover, whole-row link, sortable headers, header tooltip (dotted underline) for a column that needs explaining, group heading rows, a total in the last row. Selected row `sage-soft`. |
| `Section` (`ui/heading`) | Heading with its count and an optional "all" link or actions (Home's sections build on it). |
| `Heading` (`ui/heading`) | `level="page\|section\|subsection\|label"`; the only place type sizes for headings live. |
| `Surface` (`ui/surface`) | The card: flat, bordered, `bg-card`; `compact` (`p-3`), default (`px-4 py-3`) or `none` padding. `CARD` and `POPOVER_SURFACE` are its classes for another element. |
| `Callout` (`ui/callout`) | `tone="neutral\|attention\|error\|success"`, an icon, a line, optional actions. The paused banner, the amber and red notes, `ErrorState`'s box and `RefreshFailed` are all this. The page-level banners (`home/banners`: Paused, with Resume in Settings for an admin; the public view's "Public view, read only. Sign in to interact." with Sign in; and a signed-in viewer's "Read only. You can view this project. Your access comes from GitHub: write access to its repository lets you act here.", with no action) are a Callout without radius, full width. `NeedsYouCard` stays (its notification type icon and body are specific) but takes its frame from Callout `attention`. |
| `Popover`, `Menu`, `Dialog` (`ui/popover`, `ui/menu`, `ui/dialog`) | One surface with `shadow-popover` / `shadow-modal`, the z-index layers, Escape and outside click, focus handling. Four menu shapes: the select's list (selected row ticked), an action menu (icon, label, key hint, group titles, a separator before the destructive item), a switcher (search field, list, a footer action) and a multi-select (checkbox rows, Clear and a count). Rows `px-2 py-1.5`, the hovered row `accent` (`MenuItem`, `MenuGroupTitle`, `MenuSeparator`, `MenuFooter`). The user menu is an action menu with a Theme group (Light, Dark, System, the current one ticked). A dialog's title is a Section heading with the close button at its right. One exception: a combobox's result list (the command box), whose focus stays in its field while the arrows move the active option, is not a `Popover`; it takes the same surface (`POPOVER_SURFACE`) on the dropdown layer (z 30) under its field. |
| `Tooltip` (`ui/tooltip`) | One tooltip: popover surface, the Small style (12 px), at most 288 px, no arrow, radius 6, `shadow-popover`. A chart's tooltip is the same surface with a title and series rows (swatch, name, mono value): `ChartTooltip`, placed by the chart. |
| `CompactNumber` (`compact-number`) | A token count, turns or aggregate figure (Insights, Home, the projects table, a run's usage tables, the step panel, the answer card) from 1,000 as `1.2K`, `3.4M`, `5.6B`, a cost from $1,000 as `$1.2K` (`formatCompact`, `formatCompactUsd` in `lib/format`), the exact value in a `Tooltip` on a focusable `TooltipTarget`; below 1,000 it is the exact text alone. |
| `ContentTabs` (`ui/content-tabs`) | The tabs inside a panel (a step's Prompt, Inputs, Transcript, Log): square 6 px buttons on an underline rule, selected `secondary` fill. Not the project tabs. |
| `Disclosure` | A `details` line in mono 12 px (the transcript's "Worked 7 s · ran 2 commands"); open it gets the card fill and a border. |
| `StatTile` (`ui/stat-tile`) | Label (Label style), value (Stat style), a note (Small, `status-passed` or `status-failed` for a change). A tile with runs behind it (Insights' Runs, Needed a human, Auto merged) is a link over its whole card (`StatTiles`' `drill`): its border `sage-ink` on hover, the focus ring around the card. |
| `KeyValue` (`ui/key-value`; the task sidebar) | Group title (Label style), then rows: muted key left, mono value right. |
| `Empty`, `NoMatch`, `ErrorState`, `Loading`, `Refreshing` (`states`) | One pattern for loading, empty and error. `Loading` is a sage ring (`border-sage-soft`, `border-t-primary`, `animate-spin` only under `motion-safe`) with the read's own label, centred where the content will be, never a left-aligned line: `size="section"` (default; 20 px ring, muted label, 128 px reserved) inside a page that keeps its heading and chrome, `size="page"` (36 px ring, label in the heading font, at least half the viewport, a little above centre) when it is the whole page; `LiveQuery` takes the same `size`. `Refreshing` stays the small pulsing dot beside a heading. An empty state has its sketch (one per meaning, `sketches.tsx`: a generated pencil drawing in the logomark's style, a `PencilImage` from its masks, its source and prompt in `brand/pencil/` (`README.md` there), framed to the drawing and as large as fits its 3:2 box, centred; 120 x 80 px, `large` 576 x 384, 384 x 256 below 640 px); a list a filter emptied gets one quiet line with Clear filters, never a sketch. |
| `Composer` (`plan/composer`) | The planning page's docked composer: a top rule, the guide `Callout` (neutral while the planner asks, success once its plan is complete, error for a failed commit), a 2-row `Textarea` (Enter sends, Shift+Enter a new line), then one bar: what comes before Send at its left (Discard, Pause: secondary), the key hint in `Kbd`s, Send, and what comes after it (Commit plan), each with its icon (`delete`, `held`, `send`, `done`). One primary: Send, until Commit plan is on, which then takes it with what it writes in mono (`1 + 3`). Every action is a `Button` with `writes`; one off for a reason says why in its tooltip. Once the session ended, a `Callout` with the draft's actions takes its place: Resume planning and Discard draft while it is a draft, Continue and New task after a commit, Plan after a discard. |
| `DiffBlock` (`plan/spec-changes`) | A file's diff in a `Surface` with no padding: a sunken header row (the path in mono, a muted `Tag` `+14 −2`), then the lines in mono 12/18 without git's headers: an added line on `status-passed` at 14%, a removed one struck through, muted, on `status-failed` at 12%, a hunk header muted. |
| `ProposalCard` (`plan/proposal-cards`, `plan/edit-card`) | A proposed task in the Tasks tab: a `compact` card indented 1.5rem per level under its parent; its top row a small `StatusChip` (new `passed`, edited `waiting`, created `passed` with its link), the title (an edit's old title struck through), the planned/ready `Segmented`; its labels, priority and dependencies as muted `Tag`s; Details opens its body and criteria with Edit, Ask the planner about this and Remove (secondary, small, `writes`). |
| `PencilImage` (`pencil-image`) | A generated pencil image (the header's and the sign-in page's logomark, the empty states' sketches; `docs/spec/20-site.md`, Illustrations): two elements masked (CSS `mask-image`, `mask-size: contain`, centred) by its two masks, `web/public/brand/pencil/<name>-accent.webp` filled with `var(--sage)` and `<name>-line.webp` over it with `var(--ink)`. The masks are framed to the drawing, so it is fitted whole in the box its class sizes (square unless the class sets both sides); `alt` makes it an image of that name, without it is decorative (`aria-hidden`). The masks are made from the sources in `brand/pencil/` by `scripts/pencil_masks.py` (the pre-commit hook, CI's `--check`); a token change recolours it with no new masks. Never an `<img>` of a pencil source. |
| `TaskLink`, `PullRequestLink` (`links`) | A task always links to fact's page with a small tracker badge; a PR is a state-coloured icon and its number. |
| `StepTasks` (`run/step-tasks`) | The tasks a step filed, in its panel: a Subsection heading with the count, then a group per Created and Edited (Label-style title, a card of rows); a row is the task's title linking to its page, its short key (mono, muted) and the tracker badge, or a `TaskLink` when the mirror has no title. |
| `SideNav` (`ui/side-nav`) | A tab's left sidebar that picks its view (Insights first; `11-ui-and-notifications.md`, Insights navigation): 13rem (`w-52`), not collapsible, navigation only, beside the page's title and content from `lg` (`Page`'s `sidebar`) and above them below it. Groups: a title in the Label style (with a down chevron) and its items indented on a left rule; a group without a title lists its items at the top level. An item is a link (a pick is a URL, usually a search parameter), 32 px, an icon, its label, an optional mono bold count at the right and optional sub-items, indented the same; hover `paper-sunken`, the current item `sage-soft` with `font-medium` and `aria-current="page"` (the caller says which is current, not the router's match). A project's Inbox tab puts its controls there (Show, Sort by, Include), which live in the page's state: an item can then be a button, `aria-pressed` when current and styled as a current link, or a row with its label and a `Switch` at its right. |
| `ProjectTabs`, `HandCircle` | The active tab is circled by hand; Settings sits apart. What a viewer gets comes from `useAllowed()` (`lib/access`): Settings needs `admin` and onboarding `write`; the Inbox is every reader's, its answers disabled without `write`; an anonymous visitor also gets no project switcher and no notifications. |
| Run graph (`run/graph-*`) | A node's 2 px border is its status; dashed when not started; taken edges `graph-taken`, untaken dashed. No hand-drawn touch. |
| Log / transcript | Mono 12 px on `card`; ANSI colours from tokens. |
| Charts (`insights/*`) | `chart-*` tokens, legend with totals, tooltip, no table view. A count with runs behind it links to Runs filtered to it (`DrillLink`): a bar's segment or a day's column (`MarkLink`, a transparent link laid over the image) and its legend entry (`LegendLink`) both link, with the pointer, the 3 px `ring/50` focus ring and Enter, and the tooltip's last line says what a click opens ("Click: open these runs"). Never on human actions per day, tokens, the stage graph's nodes or a version's row. |

## Dark theme

Derived from the light theme as the tokens above; rules that are not just "swap the variables":

- Activate with `data-theme="dark"` on `<html>`, set before first paint by the inline script in `web/index.html` from the saved choice, else `prefers-color-scheme`. The user menu chooses Light, Dark or System (`web/src/lib/theme.ts`; Light and Dark are saved in `localStorage` as `fact-theme`, System saves nothing and follows the system live). Semantic tokens are declared inside each theme block (a `var()` declared on `:root` would resolve once, in light). `color-scheme` per theme makes form controls and scrollbars follow; React Flow inherits it and its `--xy-*` variables are set from the tokens in `index.css`.
- Lift with paper, not shadow: a raised surface is `paper-raised` (lighter than the page). Shadows stay for floating things only, deeper (`rgb(0 0 0 / .5)`).
- The inbox badge uses `badge-fill` (the amber at 38% over the page in dark) with ordinary `ink` for its number; the full-brightness amber glares on charcoal. Text on any other full `status-*` fill needs checking in dark.
- Destructive button text is `destructive-foreground`, not `text-white`.
- Third-party palettes must have a dark pair: the ANSI colours (`lib/ansi.ts` reads `--ansi-0` to `--ansi-15`, black on dark being invisible otherwise), markdown code blocks (sunken paper), the graph canvas (`paper-raised` with `graph-dot`).
- The logomark and the empty states' generated sketches are two masks filled with `ink` and `sage` (`docs/spec/20-site.md`, Illustrations): in dark they read as light pencil on dark paper, with no separate dark version and no pale tile (`PencilImage`).
- The dark chart series are lifted by the same rule as light but still need the dataviz validator when built.
