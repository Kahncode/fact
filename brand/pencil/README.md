# The generated pencil images

Every pencil image fact shows, in one folder: the logomark, the landing page's illustrations and the app's empty-state
sketches. Each was generated in the Gemini app (Google Workspace, no API). The prompts, and how to regenerate one image
or the whole set, are in `docs/brand/image-prompts.md`.

| File | What it is | Shown at |
| --- | --- | --- |
| `<name>.jpg` or `.png` (here) | the image as generated, 2048 x 2048, committed as is (git LFS) | never: the source |
| `web/public/brand/pencil/<name>-line.webp`, `-accent.webp` and the same in `site/src/assets/pencil/` | its two masks, framed to the drawing (cut to it plus a 3% margin), longest side at most 1200 px, written by `uv run scripts/pencil_masks.py` (git LFS; every build fills the pointers itself or checks out with LFS: the api image's `lfs` stage, the site's `prebuild`, CI's `site` job) | the app and the site, filled with `ink` and `sage` by `PencilImage`, fitted whole in its box and centred |

Every image gets the same treatment and goes to both the app and the site, so either can show any of them; the name is
unique across all of them (for a sketch, its `SketchName`). To add or replace one: generate it from its prompt, save the
original here as `<name>.png` or `<name>.jpg`, run `uv run scripts/pencil_masks.py` (the pre-commit hook does it, and
fails once so you add the masks) and commit the source with its masks. A background that is not flat, or an accent
that is not one clear green, splits badly: re-roll rather than retouch.

The check that the masks match their source renders each one again and compares the alpha within 2 of 255. Byte equality
would fail across platforms, where the floating point and the WebP encoder can differ by one, and a hash of the source
would miss a change to the script.

`brand/avatar.png` (1024 x 1024, square, never cropped round) is fact's picture on other services: the GitHub App and
the Discord bot. It is the logomark's two masks filled with the light theme's `ink` and `sage` on `paper`: render it
again and upload it there when the logomark or one of those tokens changes. `web/public/brand/avatar.png`, the app's
favicon, is the same picture at 500 x 500, and `icon-192.png` and `icon-512.png` beside it, the installed app's icons,
are plain resizes of it at 192 x 192 and 512 x 512; the site builds its own from the masks (`site/src/pages/favicon.svg.ts`).

`brand/share.html` draws `site/src/assets/share.png` (1200 x 630), the picture a link to `sofact.dev` unfurls to: the
logomark, the hero's headline and the start of its lede, from the site's tokens and fonts (`pnpm install` in `site/`
first). When one of those changes, render it again from the repository root with any Chromium: `chrome --headless
--allow-file-access-from-files --hide-scrollbars --window-size=1200,630 --screenshot=<absolute path to share.png>
<file:// URL of brand/share.html>`.
