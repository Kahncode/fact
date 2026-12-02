# Site design

The look of `sofact.dev` (`docs/spec/20-site.md`, Look). It is the web app's design system (`docs/web/design/DESIGN.md`) plus the site-only flair below: read that file first.

## Shared with the app

- **Tokens:** `src/styles/tokens.css`, generated from `docs/web/design/tokens.json` by `scripts/site_tokens.py` (never edited by hand; CI's `--check` fails when it is stale). Light only. Tailwind names them as the app does: `bg-card`, `text-ink-muted`, `border-border`, `bg-paper-raised`, `text-sage-ink`, `bg-status-failed`.
- **Fonts:** Fraunces (`font-heading`), DM Sans (`font-sans`) and JetBrains Mono (`font-mono`) as in the app, plus Caveat (`font-hand`), the site's handwriting. All self-hosted from `@fontsource-variable`; the site requests nothing from another origin.
- **Components from the app, as they are:** the run graph's nodes and edges, status chips and dots, the Needs-you callout, buttons, key-value and log rows. No hand-drawn touch on data, tables, charts or the graph.

## The page

- **Paper:** the page is `paper` with a fractal-noise grain over it (`body`, `src/styles/global.css`).
- **Dot grid:** `dot-grid`, an absolute layer of faint graph dots fading towards the edges, inside a `relative` section.
- **Reduced motion:** under `prefers-reduced-motion` nothing animates; strokes show finished, the cursor trail and the wall of runs stay still.

## Site-only flair

One rule each, filled in by the task that builds it.

- **Tape:** _to be built._
- **Hand note:** _to be built._
- **Torn section edge:** _to be built._
- **Illustration:** _to be built._
- **Cursor trail:** _to be built._
