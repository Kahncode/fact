# Design system

The rules for how fact's web app (`web/`) looks. Read it before you design, plan or change any UI, and follow it over
what a page happens to do.

These pages are the rules. `web/design/index.html` is the same system rendered, light and dark side by side with
measured contrast, and the [master mockup](mockups.md), `web/design/mockups.html`, draws every screen of the app in
every state with it: open either from the disk.

## Index

| Page | Holds |
| --- | --- |
| [foundations.md](foundations.md) | Every token and its use: colour, typography, shape, elevation, space, icons, motion, layers, layout, the dark theme. |
| [patterns.md](patterns.md) | Rules that span components: look and feel, shared patterns, UI rules, loading, empty and error states, words for numbers, destructive actions, charts. |
| [components.md](components.md) | The generic components, one per meaning: buttons, chips, fields, tables, callouts, menus, tooltips, navigation, tiles. |
| [components-product.md](components-product.md) | The look of the components that show one thing of fact's: the Needs you card, the run graph, transcripts, pool cards, Improve. |
| [components-chats.md](components-chats.md) | The same for chats and planning: the chat list, the composer, the chat popup, the proposal. |
| [pencil-images.md](pencil-images.md) | The generated pencil images (logomark, sketches, illustrations) and how a page draws one. |
| [mockups.md](mockups.md) | The master mockup: every screen in every state, where every change to the UI is drawn first. |

## Scope

This design system covers the web app. The site (`site/`) shares its tokens and components and adds its own flair,
described in [site/DESIGN.md](../../site/DESIGN.md).

The brand (voice, personality, where the palette comes from) is in [docs/brand](../brand/README.md). What each screen
does is in the spec, starting at [ui.md](../spec/ui.md).

Where these pages and the spec disagree on how something looks, change one of them on purpose, not by drift.

## Files

| File | What it is |
| --- | --- |
| `web/design/tokens.json` | Every token, light and dark: the source of truth for the design. |
| `web/design/index.html` | The preview: every token and generic component in both themes, with the contrast measured. |
| `web/design/mockups.html` | The [master mockup](mockups.md): every screen in every state, desktop and phone, light and dark. Its screens are in `web/design/mockups/`. |
| `web/design/css/` | The look both pages share: `tokens.css` (generated), `components.css`, `product.css` and an area's own `<area>.css`, the components' Tailwind classes written out. |
| `web/src/styles/index.css` | The app's styles. Its token block is generated: never edit that block by hand. |
| `scripts/design_system.py` | Writes the tokens, both themes, from `tokens.json` to `web/design/css/tokens.css` and into the token block of `index.css`. |
| `scripts/site_tokens.py` | Writes the site's `site/src/styles/tokens.css` from `tokens.json`, light only. |

The tokens and the preview live next to the code that builds from them, because nothing may read a file under `docs/`.

Both scripts take `--check`, which fails when what they write is stale. CI runs the first through
`scripts/tests/test_design_system.py` and the second in its `site` job.

## Changing a token

1. Edit `web/design/tokens.json`.
2. Run `uv run python scripts/design_system.py`, then `uv run python scripts/site_tokens.py`.
3. Look at `web/design/index.html` in both themes, its contrast table included, and at the screens of the master mockup
   that use the token.
4. Update [foundations.md](foundations.md) in the same change.

A change of `ink` or `sage` needs no new pencil masks. A change of `ink`, `sage` or `paper` needs the avatar rendered
again ([brand/pencil/README.md](../../brand/pencil/README.md)).

## Changing a component

A new component or variant goes into `web/design/` and into these pages in the same change as its code: its look in
`web/design/css/`, a generic component shown in `index.html`, and every screen that uses it in the [master
mockup](mockups.md). Shared components live in `web/src/components/ui/`.

## Changing a screen

Every screen and state is drawn in the [master mockup](mockups.md) before it is built, and a change to the UI changes
the mockup in the same PR, so it always shows the whole app.

## Principles

1. **Paper, sage, ink.** One warm neutral family and one accent. Colour carries meaning (status, PR state, chart series)
   and nothing else. Never a Tailwind palette colour (`bg-red-500`) or a raw hex in a component.
2. **Calm, hand-made, crisp data.** A coffee shop, not a tech app. The pencil touches only the active tab's loop, the
   inbox badge's blob, heading underlines and the empty states' sketches. Never data, tables, charts or the workflow
   graph.
3. **One component per meaning.** A heading, a field, a banner, a status dot is the same component on every page. If you
   need a variant, add it to the component and to `index.html`; never write a one-off recipe in a page.
4. **Desktop first, good on a phone.** Designed for a 16:9 desktop window with pages 1280 px wide. The daily pages are
   designed for a phone too: [the narrow layout](patterns.md#the-narrow-layout).
5. **Dark is the same room with the lights down.** Same hues, lightness inverted, never pure black, never a different
   personality.
