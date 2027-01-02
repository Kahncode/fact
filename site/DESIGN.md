# Site design

The look of `sofact.dev` (`docs/spec/site.md`, Look). It is the web app's design system (`docs/design/README.md`) plus
the site-only flair below: read that file first. The landing page is built; this file and the components in
`src/components/` are its reference.

## Shared with the app

- **Tokens:** `src/styles/tokens.css`, generated from `web/design/tokens.json` by `scripts/site_tokens.py` (never edited
  by hand; CI's `--check` fails when it is stale). Light only. Tailwind names them as the app does: `bg-card`,
  `text-ink-muted`, `border-border`, `bg-paper-raised`, `text-sage-ink`, `bg-status-failed`, `shadow-popover`.
- **Fonts:** Fraunces with its optical-size axis (`font-heading`), DM Sans (`font-sans`) and JetBrains Mono
  (`font-mono`) as in the app, plus Caveat (`font-hand`), the site's handwriting. All self-hosted from
  `@fontsource-variable`; the site requests nothing from another origin.
- **Components from the app, as they are:** the run graph's nodes and edges, status chips and dots, the Needs-you
  callout, buttons. No hand-drawn touch on data, tables, charts or the graph.

| Component             | Rule                                                                                                                                                                                                                                                                                                                |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Button`              | The app's four levels (`primary`, `secondary`, `tertiary`, `destructive`), square 6 px corners, a fill or a border always. `lg` (40 px) is the page's big action, `sm` (32 px) the header's. With no `href` (a link not set yet in `links.yaml`) it shows disabled.                                                 |
| `Chip`                | A status chip (dot and word, `status`), a PR state chip (`pr`), or with `tag` a mono tag. Square, bordered, on `card`.                                                                                                                                                                                              |
| `StatusDot`           | The app's five statuses, sizes 8, 10, 12, `pulse` for running. Never the only carrier of a status.                                                                                                                                                                                                                  |
| `RunGraph`, `RunNode` | The app's node and edge rules: a node's 2 px border is its status, dashed when not started; an edge into a reached node is solid `graph-taken`, else dashed `graph-untaken`; the dotted raised-paper canvas. Below 900 px it wraps left to right, each node down to its dot and name. The pencil never draws on it. |
| `NeedsYouCard`        | The app's Needs-you callout (Callout `attention`): chip, count, title, the machine detail in mono, its answers as a picture of the buttons. The hero tapes two: an agent's question and a change waiting for review.                                                                                                |
| `DayTimeline`         | A day as a chart: hour ticks, fact's work as thin `sage` bars of varied height, your lane with a `status-waiting` mark per ask, the counts in a line under it. Sample data, labelled so.                                                                                                                            |
| `SubscribeForm`       | The app's field recipe (`field` fill, 36 px) and a secondary button; posts to `/api/subscribe`, plain or with `fetch`, and says sending, the confirmation or the error under the field.                                                                                                                             |
| `Footer`              | The page's foot: the licence, the links that are set in `links.yaml` (GitHub, Sponsor once a donation link is set, Discord, Docs, Privacy), and "Built by Kahncode", the founder's only trace on the site (`footer.md`). The page has no top navigation.                                                            |
| `WorkflowCode`        | A workflow's Python in a code card, mono 13 px: decorators and keywords in bold `sage-ink`, strings in `ansi-3`. A small highlighter of its own, so the page loads no syntax library.                                                                                                                               |

## The page

- **Paper:** the page is `paper` with a fractal-noise grain over it (`body`, `src/styles/global.css`); body text 17 /
  1.6.
- **Section** (`Section`): the page's width (`wrap`, 1160 px, 28 px gutters), 112 px of padding (56 below 900 px), the
  dot grid behind. `alt` is the sunken paper with torn edges. Sections alternate plain and sunken.
- **Hero width:** the hero alone runs to 1440 px (`hero-wrap`), so its wall and cards sit well right of the copy; from
  1300 px its right side is 840 px wide, 640 px below.
- **Dot grid:** `dot-grid`, an absolute layer of faint graph dots fading towards the edges, inside a `relative` section.
- **Split** (`split`, `split-rev`): copy and picture side by side (1 : 1.15), copy right with `split-rev`; one column
  below 900 px.
- **Section heading** (`SectionHeading`): the mono uppercase eyebrow in `sage-ink`, the title in Fraunces at 29-48 px
  (32-64 px `display`), words to underline named by the copy (`mark`).
- **Copy apart from layout:** every word comes from `src/content/landing/`, every link from `src/data/links.yaml`, every
  figure from `src/data/facts.json` (the proof section's brought up to date in the browser, the commits from GitHub by
  `src/scripts/commits.ts`), every number of a sample widget from `src/samples/landing.yaml`. A component types none.
- **Reduced motion:** under `prefers-reduced-motion` nothing animates; strokes show finished and the wall of runs stands
  still.
- **Below 900 px** the hero's right side (the wall, the cards) is hidden and the hero stacks; splits go to one column; a
  hand note is a line after what it talks about; nothing lies over text. `wide-only` (a class, also on a `<span>` in the
  copy) leaves out what a phone does without: the config section's graph, a clause of long copy. The practice cards are
  one sheet below 640 px.
- **Sources flow:** the integrations read left to right at every width, source, task, PR, with the arrows between them;
  below 500 px of its container the columns narrow and each stamp goes under its name.

## Site-only flair

- **Tape** (`Tape`): an 84 × 24 px strip of `--tape` (translucent yellow-beige) with `shadow-sm`, rotated a few degrees,
  over a card's top edge.
- **Note card** (`NoteCard`): a UI re-render taped to the page: the app's surface with `shadow-popover`, rotated ±1-2°,
  one or two tapes. `tone="attention"` is the Needs-you fill.
- **Hand note** (`HandNote`): a margin note in Caveat bold, 24-25 px, `sage-ink`, rotated −4° to 3°, placed absolutely
  beside what it talks about, never over it. Lowercase, like a note.
- **Torn section edge** (`torn`): a 14 px wavy strip of the page's paper over the top and the bottom of a sunken
  section.
- **Illustration** (`Illustration`): a generated pencil image beside a section's copy, never the hero and never the
  subject, large on a wide screen (a box of about 520 px, 720 px for the centred scary section) and, below 900 px, in
  the section's top-right corner, 85 to 185 px wide (`PHONE` in `Illustration`: each about the same area), inside the
  page's margin, floated by `SectionHeading` so the title and copy run round it and never under it, drawn as two masked
  layers (`PencilImage`: CSS `mask`, `contain`, centred) from its masks `src/assets/pencil/<name>-line.webp` (filled
  with `--ink`) and `<name>-accent.webp` (with `--sage`, under it), so the tokens colour it and no square shows on the
  paper. A person commits the source `brand/pencil/<name>.png` (or `.jpg`) and the masks `scripts/pencil_masks.py` makes
  from it (the pre-commit hook writes them; `docs/design/pencil-images.md`, Pencil images). Until its masks are
  committed the slot is a dashed box naming the picture. It always has its alt text.
- **Logomark:** the same two masked layers (and the favicon, `src/pages/favicon.svg.ts`: the two masks in one SVG built
  at build time, filled with the tokens' `sage` and `ink` on `paper`, framed as `brand/avatar.png`) (`PencilImage`),
  from `src/assets/pencil/logomark-*.webp`, made from `brand/pencil/logomark.png` like the app's.
- **Wall of runs** (`RunWall`): columns of mono run lines (as many as fit, from the right edge, the left one fading out)
  (✓ in ANSI green, ✗ in ANSI red) at 62% opacity, scrolling up together, one speed and in step so the rows stay level,
  behind the hero's cards, faded at top and bottom. Built at build time from the seeded sample list.
- **Soon stamp** (`Soon`): mono capitals in `status-waiting` in a double border, turned −6°, like a rubber stamp: on a
  source card or beside a line, for what the page shows but is not built yet. Its `done` tone, in `sage-ink`, stamps
  what is there today (a source card's "today", "yours"; the hero's "Private beta").
- **Illustration framing**: every pencil image's masks are cut to the drawing plus a thin margin
  (`scripts/pencil_masks.py`), so its `width` and `height` bound the drawing itself, which takes the largest size of its
  own proportions that fits them; no layout works around empty canvas.
- **Cost trend** (`CostTrend`): the workflow dashboard's spread chart as static SVG: a daily median in `sage-ink` over
  the half-of-the-runs band in `sage` at 40%, dashed `v<n>` marks where each version first ran, dollar gridlines, the
  first and last medians written by their dots, a key for all three marks. Data, so no hand-drawn touch.
- **The pencil** (`Pencil`, `src/scripts/pencil.ts`): rough.js strokes at roughness 2 and bowing 0.8, masked with a
  graphite grain filter: a notebook doodle on the words a heading names (`mark`, its `doodle` in the copy:
  `data-pencil="underline"`, `"double"` in `sage`, or `"ticks"`, three emphasis ticks in `graphite`), sprinkled on some
  titles, not all, and arrows in `sage-ink` from an element to the one it points at (`data-pencil-arrow="<id>"`). Beside
  or around text, never on data, a table, a chart or the run graph. A title that wraps is marked under its last line; an
  arrow over a short gap is one steadier stroke. Each stroke draws itself (stroke-dashoffset) when a fifth of its
  section is in view, and all are redrawn when the window is resized. Without JavaScript none is drawn and the page is
  complete.
