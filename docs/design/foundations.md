# Design foundations

Every token of the design system and how it is used. The values come from `web/design/tokens.json`, which wins if this
page ever differs; [README](README.md) says how to change one.

Tokens are CSS variables declared for `:root` (light) and `[data-theme="dark"]`, exposed to Tailwind through `@theme
inline` (`bg-field`, `bg-badge-fill`, `text-destructive-foreground`, `shadow-popover`).

## Colour

Components use the **semantic** names (`bg-card`, `text-muted-foreground`, `border-border`, `bg-primary`), or the
**brand** names where they read better (`bg-paper-sunken`, `text-ink-muted`, `text-sage-ink`). Never a raw hex, never a
Tailwind palette colour.

### Brand colours

| Token | Light | Dark | Use |
| --- | --- | --- | --- |
| `paper` | `#f0ece1` | `#1d1c19` | The page. |
| `paper-raised` | `#f8f6ef` | `#272622` | Cards, tables, popovers. In dark this lighter paper, not the shadow, is what lifts a surface. |
| `paper-sunken` | `#e6e1d3` | `#161512` | Tracks (the segmented control), wells, fields, hover fill. |
| `sage` | `#5a7560` | `#86a28b` | Accent **fill**: primary button, focus ring, hand-drawn loop, small marks. Never small text. |
| `sage-ink` | `#4f6553` | `#a9c5ae` | Accent **text and lines**: links, the active icon, the graph's taken edges. |
| `sage-soft` | `#dfe7dc` | `#2b372e` | The fill of a selected row. |
| `ink` | `#2f2e2b` | `#ece7da` | Text. |
| `ink-muted` | `#66625b` | `#a49e91` | Secondary text: captions, column headers, placeholders. |
| `line` | `#d5cebf` | `#3c3a34` | Every border and divider. |

`sage` and `sage-ink` are close in lightness and told apart by use: one is a fill, the other a text colour.

`sage` is dark enough that text on the primary button reads at 4.68:1. `ink-muted` reads at 4.64:1 on the sunken paper
and 5.61:1 on a card.

### Semantic colours

| Token | Points at |
| --- | --- |
| `background` | `paper` |
| `card`, `popover` | `paper-raised` |
| `secondary`, `muted`, `accent` | `paper-sunken` |
| `foreground`, and the `-foreground` of `card`, `popover`, `secondary`, `accent` | `ink` |
| `muted-foreground` | `ink-muted` |
| `primary`, `ring` | `sage` |
| `primary-foreground` | `paper-raised` in light, `paper` in dark |
| `border`, `input` | `line` |
| `field` | `paper-sunken`: a field's fill, always inset whatever it sits on; focus lifts it to `card`. |
| `destructive` | `status-failed` |
| `destructive-foreground` | `#ffffff` in light, `paper` in dark: text on a destructive fill, never `text-white`. |
| `badge-fill` | `status-waiting` in light; in dark, that amber at 38% over `paper`, since full amber glares on charcoal. |

### Status

A status colours a run, step, task or project. The typed `Status` of `web/src/lib/status.ts` names it; a component takes
a status, never a `bg-status-*` class string.

| Token | Light | Dark | Means |
| --- | --- | --- | --- |
| `status-queued` | `oklch(0.8 0.02 85)` | `oklch(0.5 0.02 85)` | Queued, not started, skipped, not approved, stopped, paused. |
| `status-waiting` | `oklch(0.72 0.14 70)` | `oklch(0.86 0.14 80)` | Waiting, and anything that needs a person. |
| `status-running` | `oklch(0.6 0.09 235)` | `oklch(0.78 0.09 235)` | Running. |
| `status-passed` | `oklch(0.5 0.08 150)` | `oklch(0.72 0.11 150)` | Passed, succeeded. |
| `status-failed` | `oklch(0.42 0.14 28)` | `oklch(0.68 0.15 28)` | Failed, errors, destructive. |

Each status differs in lightness as well as hue, so a run reads without colour. In dark the lightness spread is
narrower, so the hue and the word carry it.

A status dot is never the only carrier: pair it with its word or a tooltip.

### Pull requests, charts, graph and logs

| Token | Light | Dark | Means |
| --- | --- | --- | --- |
| `pr-open` | `oklch(0.52 0.12 150)` | `oklch(0.72 0.12 150)` | An open PR. |
| `pr-merged` | `oklch(0.5 0.15 300)` | `oklch(0.74 0.13 300)` | A merged PR. |
| `pr-closed` | `oklch(0.5 0.16 28)` | `oklch(0.68 0.15 28)` | A closed PR. |
| `mark-claude` | `#d97757` | `#d97757` | Claude's mark keeps its own orange, a brand mark's colour (`color.brand-mark`): Claude Code's icon in the model picker. Any other brand mark is the text's colour. |
| `chart-auto-merged` | `oklch(0.56 0.12 150)` | `oklch(0.68 0.12 150)` | Runs auto merged. |
| `chart-human-review` | `oklch(0.74 0.13 120)` | `oklch(0.82 0.13 120)` | Runs merged after human review. |
| `chart-other` | `oklch(0.65 0.11 240)` | `oklch(0.72 0.1 240)` | Other outcomes. |
| `chart-failed` | `oklch(0.46 0.16 28)` | `oklch(0.64 0.16 28)` | Failed runs. |
| `chart-opened` | `oklch(0.647 0.119 57)` | `oklch(0.76 0.12 57)` | Human actions opened. |
| `chart-resolved` | `oklch(0.528 0.104 251)` | `oklch(0.72 0.1 251)` | Human actions resolved. |
| `chart-project-1` | `#3b73c4` | `#5a92dd` | Insights across projects: a project, by its cost rank. |
| `chart-project-2` | `#d9713a` | `#d9713a` | Insights across projects: a project, by its cost rank. |
| `chart-project-3` | `#0f9f8a` | `#14a08c` | Insights across projects: a project, by its cost rank. |
| `chart-project-4` | `#cf9412` | `#c08a1a` | Insights across projects: a project, by its cost rank. |
| `chart-project-5` | `#cf6a98` | `#cf5f92` | Insights across projects: a project, by its cost rank. |
| `chart-project-6` | `#3d7f2e` | `#4c9a3c` | Insights across projects: a project, by its cost rank. |
| `graph-dot` | `#c8bea9` | `#3a382f` | The run graph canvas's dots; the canvas is `paper-raised`. |
| `graph-taken` | `sage-ink` | `sage-ink` | Edges a run took. |
| `graph-untaken` | `#a49d8e` | `#6e695d` | Edges a run did not take, dashed; the scrollbars' thumb. |

Logs and transcripts use 16 ANSI colours, `--ansi-0` to `--ansi-15` (`color.ansi` in `tokens.json`: 0 to 7 normal, 8 to
15 bright), each with a light and a dark value.

- Light, 0 to 7: `#2f2e2b` `#a33a2a` `#4f7a4f` `#8a6a12` `#33609a` `#7f4a8a` `#2b7a7a` `#6b6760`. Light, 8 to 15:
  `#57544e` `#c0503d` `#5f9460` `#a8832a` `#4a7cc0` `#9a62a6` `#3a9494` `#8c877d`.
- Dark, 0 to 7: `#7a7467` `#e36558` `#69b27a` `#e0b255` `#6ea4e4` `#c08ccb` `#5fc0c0` `#ece7da`. Dark, 8 to 15:
  `#a49e91` `#f0877b` `#8ccb9a` `#f2c97a` `#8fbcf0` `#d7a9e0` `#85d6d6` `#fffaf0`.

### Tints

A callout's fill is its status colour at 10 to 15% over the surface (`bg-status-waiting/15`), its border the same colour
at 40 to 50%. The formula is the same in both themes.

### Contrast

Text needs 4.5:1; large text and meaningful UI marks need 3:1. Every pair must pass in both themes.
`web/design/index.html` computes the ratios from the live tokens.

## Typography

Fraunces sets headings, DM Sans text, and JetBrains Mono keys, ids, SHAs, numbers, tags and logs. All three are
self-hosted variable fonts.

| Style | Size / line | Font, weight | Tailwind | Use |
| --- | --- | --- | --- | --- |
| Page title | 30 / 36 | Fraunces 600 | `text-3xl font-semibold` | The page's `h1`, once. |
| Section | 18 / 28 | Fraunces 600 | `text-lg font-semibold` | `h2`: a page's sections, a panel's or dialog's title. |
| Subsection | 16 / 24 | Fraunces 600 | `text-base font-semibold` | `h3`. |
| Body | 14 / 20 | DM Sans 400 | `text-sm` | Everything else: rows, forms, buttons, prose. |
| Label | 12 / 16 | DM Sans 500, muted | `text-xs font-medium text-muted-foreground` | Field labels, sidebar group titles, column headers. |
| Small | 12 / 16 | DM Sans 400 | `text-xs` | Captions, timestamps, hints, tooltips. |
| Stat | 24 / 32 | JetBrains Mono 700 | `font-mono text-2xl font-bold` | A headline number (Insights' stat tiles). |
| Mono | 12 to 14 | JetBrains Mono 400, 700 for numbers | `font-mono` | Keys, ids, SHAs, counts, tags, logs. |

A heading is a **level**, not a size: use the level's component ([Heading](components.md#heading)). Never put `text-xl`
or `font-heading text-lg` on an `h2` by hand.

A section's count is mono bold beside its title (`Needs you 3`). Prose is capped at 72 characters a line (`.reading`).

## Shape

One radius, 6 px (`rounded-md`; `sm`, `lg` and `xl` map to the same). A mark inside a control takes 4 px (`rounded-xs`,
token `radius.mark`): a checkbox, a switch and its knob, a key cap, the segmented control's chosen segment. No
`rounded`, no `rounded-[…]`.

**No pills.** Every chip, badge, count, filter chip and switch is square-cornered. Nothing is `rounded-full` but a
status dot, an avatar, a radio button and the ring of a loading spinner.

## Elevation

A surface is flat and bordered. A shadow means it floats above.

| Token | Light | Dark | Use |
| --- | --- | --- | --- |
| `shadow-sm` | `0 1px 2px rgb(47 46 43 / 0.08)` | `0 1px 2px rgb(0 0 0 / 0.4)` | Only a small raised thing inside a surface: the selected segment, a graph node. |
| `shadow-popover` | `0 8px 24px rgb(47 46 43 / 0.12)` | `0 8px 24px rgb(0 0 0 / 0.5)` | Tooltips, menus, dropdowns, controls floating over a canvas. |
| `shadow-modal` | `0 16px 48px rgb(47 46 43 / 0.2)` | `0 16px 48px rgb(0 0 0 / 0.6)` | Dialogs and the step panel's sheet. |

Tailwind's other shadows are switched off (`--shadow-*: initial`). Never write a shadow as an inline `rgba`.

## Space

The scale has a 4 px base: `0.5 1 1.5 2 3 4 6 8` (2, 4, 6, 8, 12, 16, 24, 32 px). Steps `5`, `7` and `10` and up are off
the scale.

| Where | Space |
| --- | --- |
| An icon and its label | `gap-2`; `gap-1.5` in a small chip |
| Cards or rows in a group | `gap-3` |
| A page's sections | `gap-6` |
| Surface padding | compact `p-3`, default `px-4 py-3`, dialog `p-6` |
| Page padding | `px-4 sm:px-6`, `py-6 sm:py-8` |

Control heights are 32 px (`h-8`: filters, toolbars, dense forms), 36 px (`h-9`: a form's field, a button) and 40 px
(`h-10`: a page's one big action).

## Icons

Icons are Lucide, one per concept, named in `web/src/lib/icons.ts` and drawn with `Icon`. Brand marks Lucide does not
draw are components of `web/src/components/icons.tsx`: `GitHubMark`, and the harnesses' (`ClaudeMark`, `OpenAIMark`,
from T3 Code, MIT) through `HarnessMark`, with the `agent` icon for a harness without one. They sit next to labels
across the UI. An icon is 16 px (`size-4`) beside a label, 20 px (`size-5`) as a row's notification type icon.

Every call to action has its icon, one per meaning, before its label; `external` comes after it, on a link that leaves
fact. Cancel has none, nor do Skip and Next on the agent's question, which only move through the card.

| Name | Lucide icon | Meaning |
| --- | --- | --- |
| `done` | CircleCheck | Every action that finishes something (Done on a held task, Commit plan, Save on a proposed task), and a finished run's status. |
| `held` | Pause | Every pause, and Halt. |
| `start` | Play | Starts work now: Run, a pool's Resume, the kill switch's Release. |
| `stop` | CircleStop | Stop: on the run page, on a gate's card, a gate's chat's Stop the run, and the composer's while it dictates. |
| `retry` | RotateCcw | Do it again: Reschedule, Try again. |
| `delete` | Trash | Every discard or delete. |
| `drop` | Ban | Drop: a task closed as not planned, or an experiment removed, in a chat on results. |
| `ai` | BotMessageSquare | Hands work to an agent: Plan, Chat, Open chat, Continue, Fix, AI edit, Analyze, Ship and Drop on an experiment, a comparison report's next steps, New experiment, New scorer, New task; and Chats (its tabs, New chat). |
| `yourAgent` | ClipboardCopy | With your agent: a chat's prompt, to copy into the person's own coding agent. |
| `send` | SendHorizontal | Sends a message, and Answer on a question gate. |
| `attach` | Paperclip | Attaches files to a chat's message: an icon button named "Attach files", in every composer. |
| `dictate` | Mic | Turns speech into the message's text: an icon button named "Dictate", after `attach`. |
| `approve`, `decline` | ThumbsUp, ThumbsDown | The two buttons of a gate that is a choice; `approve` is also a chat's Take every recommendation. |
| `confirm` | UserCheck | Confirms a repository a project names. |
| `add` | Plus | Creates something: New project, Add task, Connect a runner. |
| `compare` | GitCompareArrows | Compares an experiment's variants, a chat's on results included. |
| `needsHuman` | Hand | **Needs human action**: a person does what is asked, then chooses Done. |
| `question` | MessageCircleQuestionMark | **Needs instruction**: a person answers or says how to go on. |
| `dangerZone` | OctagonAlert | Admin's Danger zone page, in its sidebar. |
| `queue`, `scheduled`, `tasks`, `finished` | ListOrdered, CalendarClock, SquareCheck, ListChecks | The Tasks tab's views: Queue, Scheduled, All tasks, Finished. `scheduled` is also onboarding's Connect later. |
| `improve`, `benchmark`, `scorer` | FlaskConical, Gauge, Star | The Improve tab and its Experiments; Benchmarks; Scorers. |
| `picker` | ChevronDown | A button opening a list to pick from: the composer's model picker, a sidebar's views, a step's tabs and its attempts on a narrow window, where a chat runs (`AgentSplitButton`). Also a project banner's "+2 more", which opens its other problems. |
| `previous`, `next` | ChevronUp, ChevronDown | Moves to the one before or after in what is stepped through: an error, a search match (the narrow layout). |
| `fold`, `unfold` | ChevronDown, ChevronUp | Folds what the agent asks to one line, and shows it again. |
| `forward` | ArrowRight | The next of what the agent asks, beside `back`. |
| `fullScreen` | Maximize | Opens a file full screen: an icon button at its top right, after `copy` on a text and on a reply's code block. |
| `file` | File | A file a chat's reply shows that is only downloaded, before its name. |
| `enter` | DoorOpen | Enters a project once its setup is over: onboarding's Open. |
| `back` | ArrowLeft | Back to the list a detail page came from, in the narrow layout's header; Back to chat from a file full screen; the question before. |
| `menu` | Menu | More in the narrow layout's bottom bar: the project's other tabs. |
| `actions` | Ellipsis | `⋯`: a page's other actions, in a sheet (the narrow layout). |
| `filters` | ListFilter | Opens a list's filters and order in a sheet (the narrow layout), and that sheet's Show results. |

`needsHuman` and `question` are the two needs' icons, on the inbox row, its chip and the Needs you card; never on a
button.

Icon buttons are borderless in headers and the page's chrome. Only a control floating over a canvas (the graph's zoom
and follow) takes a border and a shadow, to stand off what is drawn under it.

## Motion

- Colour changes take 150 ms ease (`transition-colors`).
- The step panel opens in 280 ms, `cubic-bezier(0.22, 1, 0.36, 1)`, and closes in 220 ms, `cubic-bezier(0.64, 0, 0.78,
  0)`.
- Nothing else animates but the spinner (a button's pending icon, the `Loading` ring) and a status dot's pulse for
  something going on now.
- `prefers-reduced-motion` turns all of it off.

## Layers

The z-index layers are sticky 20, dropdown 30, side panel 40, modal 50, tooltip 60.

## Layout

A page sits in `Page` (`web/src/components/page.tsx`), centred: `wide` is 1280 px (`max-w-7xl`: data pages, pane
layouts), `narrow` 896 px (`max-w-4xl`: a page with little to show).

Width goes to panes side by side (list and detail, main column and sidebar, graph and step panel), never to longer
lines. One table per page fills its column, so tables line up. Two sections side by side stretch their cards to the
taller one.

A tab's left sidebar ([SideNav](components.md#sidenav)) takes its 13rem beside the title and content from `lg`, inside
the 1280 px, and sits above them below `lg`. From a window of 108rem it hangs in the left margin, outside the 1280 px,
so the content stays where it would be without a sidebar. The graph and the step panel share what remains.

Below 1280 px a page's right sidebar moves under its main column and the step panel becomes a sheet.

The Inbox, a project's and Home's, is one grid: its sidebar (13rem), a clamped list column and the item pane, with the
sidebar and the pane sticky.

Below `lg` (1024 px) every page takes the [narrow layout](patterns.md#the-narrow-layout).

### Full-window pages

The Chats tab (a project's, and Home's at `/chats`) takes the whole window under the header (`FillMain`,
`web/src/components/fill-main.tsx`), past the 1280 px page. Each pane is as tall as the rest of the window (`--fill`)
and scrolls on its own.

- The chat list is the left sidebar: 18% of the window until dragged, from 240 px to 25%.
- The opened chat is the session page: its header, conversation and docked composer centred in their room, 1280 px wide
  at most.
- The plan is the right sidebar, on `card`: 28% until dragged, from 320 px to 45%.

Both sidebars are always open and resized with their [PanelHandle](components.md#panelhandle).

With no chat opened, the pane is the `cups` empty state at the page size, hidden below `lg` while there are chats.

From `lg` to 1280 px the plan sits under the conversation. Below `lg` the list, the conversation and the plan each take
the whole window, one at a time.

## Scrollbars

One scrollbar everywhere, from the base layer of `web/src/styles/index.css`: no track, a rounded 4 px thumb in
`graph-untaken`, 6 px and `sage` under the pointer, in 10 px of room. Firefox, which shapes its own, draws its thin one
in the same colour. A touch screen keeps its own.

## Dark theme

The dark theme is the light theme's tokens re-derived: lightness inverted, hue and low chroma kept. These rules are more
than swapping variables.

**Choosing it.** `data-theme="dark"` on `<html>` activates it. The inline script in `web/index.html` sets it before
first paint from the saved choice, else light, so a page never flashes the other theme.

The user menu offers Light, Dark or System (`web/src/lib/theme.ts`). The choice is saved in `localStorage` as
`fact-theme`, and System follows `prefers-color-scheme` live.

**Where tokens are declared.** Semantic tokens are declared inside each theme's block: a `var()` declared on `:root`
alone would resolve once, in light.

`color-scheme` is set per theme, so form controls follow. React Flow inherits it, and its `--xy-*` variables are set
from the tokens in `index.css`.

**Lift with paper, not shadow.** A raised surface is `paper-raised`, lighter than the page. Shadows stay for floating
things only, and are deeper.

**Text on fills.** The inbox badge uses `badge-fill` with ordinary `ink` for its number. Destructive button text is
`destructive-foreground`. Check text on any other full `status-*` fill in dark.

**Third-party palettes need a dark pair.** This holds for the ANSI colours (`web/src/lib/ansi.ts` reads the variables;
black on dark would be invisible), markdown code blocks (sunken paper) and the graph canvas (`paper-raised` with
`graph-dot`).

**Pencil images** are two masks filled with `ink` and `sage`, so in dark they read as light pencil on dark paper, with
no separate dark version and no pale tile ([pencil images](pencil-images.md)).

**Chart series** are lifted by the same rule as light, and a dark series still needs the dataviz validator's run when it
is built.
