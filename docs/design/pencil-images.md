# Pencil images

How fact's generated pencil images are made, stored and drawn: the logomark, the app's empty-state sketches and the site's illustrations. Every image gets the same treatment, whatever shows it.

The prompts, and how to generate an image again, are in [image-prompts.md](../brand/image-prompts.md). The steps for adding or replacing a file are in [brand/pencil/README.md](../../brand/pencil/README.md).

## Illustrations

Images are made by hand in the Gemini app, from one meta prompt (the house style) and one short subject per image. A Google Workspace plan has no API image quota, and the Gemini API has no free image tier. Automating it through the API is undecided, and belongs with generated logos in the [backlog](../spec/backlog.md).

Each generated image is a **source** and is never shipped. It has three colours: a flat light background, graphite strokes and one green accent. It is committed as `brand/pencil/<name>.png` (or `.jpg`), its name unique across all of them.

A source is generated again when its background is not flat, its accent is not one clear green, or it holds text. It would split badly, so re-roll rather than retouch.

### The logomark

The logomark is the generated pencil portrait, drawn the same way as the illustrations: its pencil in `ink`, its disc in `sage`. It is right on light and dark grounds, in the app and on the site, with no separate dark version.

### Masks

`scripts/pencil_masks.py` splits each source into two masks, white with an alpha channel and holding no colour:

- `<name>-line.webp`: how strongly each pixel is pencil. Pressure and hatching survive as opacity.
- `<name>-accent.webp`: how much of each pixel is the accent, whole under the strokes over it.

Graphite multiplies what it is drawn on. So a pixel's chromaticity gives the accent under a stroke, and its luminance, against what lies under it, gives the stroke's strength.

### Framing

Each mask is cut to the drawing plus a thin margin, 3% of its longest side, and its longest side is at most 1200 px. The generated canvas carries wide empty margins of no reliable size, so without the cut every layout would work around them.

A page fits the drawing whole in its box and centres it (`mask-size: contain`), so the drawing touches the box on its longer side.

### Where the masks go

Every image's masks go to both the app (`web/public/brand/pencil/`) and the site (`site/src/assets/pencil/`), so either can show any image.

The masks are committed beside the code that shows them, in git LFS like every image, so making them again does not grow the repository's history for good.

Every build that uses the masks gets the real files, whether or not its checkout fetched LFS. CI's `site` job checks out with LFS. The other builds fill the pointers themselves from GitHub's LFS batch API, each file checked against its size and SHA-256: the site's `prebuild` (`site/scripts/lfs-fetch.ts`) and the api image's `lfs` stage (`deploy/api/lfs_fetch.py`).

A mask is never edited by hand: CI's `lint` job fails when a committed mask does not match its source (`scripts/pencil_masks.py --check`).

The site has a fetch script of its own so that a Cloudflare build needs no Python and no path outside `site/`.

### When the masks are made

The masks are made on the machine that adds or changes a source, before the commit. A pre-commit hook runs the script when a source or the script changes, and stops the commit while a mask is out of date.

CI runs the script with `--check` and fails on a mask that does not match its source. A token change needs no new masks.

## PencilImage

`PencilImage` draws one image: one component in the app (`web/src/components/pencil-image.tsx`, React) and one on the site (Astro). It stacks two elements masked by the two files (CSS `mask-image`, centred): the accent filled with `var(--sage)`, the line over it with `var(--ink)`.

The image so follows the theme at once, and any token, a per-section value or a daily variant can colour it.

- Its class sizes its box, square unless the class sets both sides.
- With `alt` it is an image of that name. Without, it is decorative (`aria-hidden`).
- Never use an `<img>` of a pencil source.

In dark the drawing reads as a negative: light pencil on dark paper, the face and every enclosed area taking the page's own colour. A light-filled face does not work, as its automatic fill leaves artifacts.

## Sketches

An empty state's sketch is a `Sketch` (`web/src/components/sketches.tsx`): a `PencilImage`, one drawing per meaning, a scene rather than an object. [Patterns](patterns.md#empty) says when a state gets one.

| Sketch | Drawing | Meaning |
| --- | --- | --- |
| `coffee` | A steaming cup of coffee | Nothing needs you (an empty inbox); an experiment or a comparison not analysed. |
| `seedling` | A seedling in its pot | No project yet; no experiment; no proposal yet; no finished task yet. |
| `ticked` | A list, every line ticked | No open task; no task ready. |
| `clock` | An alarm clock, asleep | No scheduled task; a benchmark task or a comparison that never ran; no live run scored in 90 days; no usage yet. |
| `folder` | An empty folder | No file, or a run's files deleted; no scorer, or no run scored yet; no change yet in a session's panel. |
| `boat` | A paper boat on calm water | No run yet; no benchmark; no stage, step or version ran. |
| `signpost` | A signpost pointing both ways | A page, project or scorer that is not there. |
| `factory` | A small factory, nothing running | No runner connected. |
| `cups` | Two cups of coffee on a table | No chat open, a new chat before its first message, or a task's chat not started; no comparison. |

Every sketch covers the same area at a size, in a box of its own aspect, so a tall drawing and a wide one weigh the same. The area is that of a 256 px square at `page` (176 px below 640 px), of a 128 px square at `section` and of a 64 px square at `small`.

The aspects are `SKETCH_ASPECTS` in `web/src/lib/sketches.ts`, checked against the masks by `sketches.test.tsx`. Update them when a source is recropped.
