# The empty states' sketches

One pencil drawing per meaning, shown by `Sketch` (`web/src/components/sketches.tsx`) in the empty states
(`web/src/components/states.tsx`). Each was generated in the Gemini app (Google Workspace, no API) in the logomark's
style: the meta prompt below once at the start of a chat, then the image's `SUBJECT:` line, four variants asked for and
one picked.

| File | What it is | Shown at |
| --- | --- | --- |
| `<name>.jpg` (here) | the image as generated, 2048 x 2048, committed as is (git LFS) | never: the source |
| `web/public/brand/pencil/<name>-line.webp`, `-accent.webp` | its two masks, 320 px, written by `uv run scripts/pencil_masks.py` (git LFS; the api image's `lfs` stage fetches them) | the app, filled with `ink` and `sage` by `PencilImage`, at most 160 px high (the large sketch's 240 x 160 box) |

To add or replace one: generate it as below, save the original here as `<name>.png` or `<name>.jpg` (the name is its
`SketchName`), run `uv run scripts/pencil_masks.py` (the pre-commit hook does it, and fails once so you add the masks)
and commit the source with its masks. A background that is not flat, or an accent that is not one clear green, splits
badly: re-roll rather than retouch.

## Meta prompt

```text
You are illustrating for fact, a calm, craft-minded software tool. Every image you make follows this house style exactly. I will give you only a SUBJECT each time; the style below never changes.

MEDIUM
A hand drawing in graphite pencil on warm cream paper, scanned flat. Confident, loose, slightly imperfect linework by a skilled illustrator: lines overshoot corners, a few construction lines are left in, nothing is ruler-straight or perfectly symmetrical. Very light shading: a few hatching strokes and a soft smudge, never filled tone.

PALETTE (three things only)
1. Background: one flat, uniform warm cream (#F0ECE1), edge to edge. No vignette, no gradient, no shadows, no paper edges, no border. A very faint paper grain is fine.
2. Line: graphite grey-black (#2F2E2B), with varying pressure.
3. One accent: a single flat shape in muted sage green (#748D78), usually a solid disc behind or beside the subject, slightly off-register as in a risograph print. Use the accent exactly once, as the SUBJECT says. No other colours.

COMPOSITION
Square, 1:1. One scene, centered, a few elements at most, with generous empty space around it (at least 15% margin on every side) so it can be cut out. Side-on or three-quarter view, calm and readable at small size.

TONE
Warm, humane, quietly witty. Calm, never cute, never corporate, never science fiction.

NEVER
Text, letters, numbers, logos, signatures, watermarks, frames or borders. Gradients, glow, neon, 3D, photorealism, digital airbrushing, heavy shading, busy backgrounds, symmetrical clip-art, a stock-icon look. No faces unless the SUBJECT asks for one.

OUTPUT
One image, square. The cream background must be perfectly flat so it can be removed later.
```


## Subjects

Each sent as `SUBJECT: ...`; the first word is the file name.

- **coffee** (nothing needs you): A steaming cup of coffee on a saucer, standing on a plain desk line, with a closed notebook beside it. Three curls of steam rise from the cup. Calm, finished, nothing left to do. ACCENT: the three steam curls in sage; no disc.
- **seedling** (no project yet): A small seedling with two leaves growing out of a simple clay pot, the first day of a garden. ACCENT: a sage disc behind the plant, like a low sun.
- **ticked** (no open task): A sheet of lined paper on a clipboard with five lines, every one with a hand-drawn tick, and a pencil lying across the bottom. ACCENT: the ticks in sage.
- **clock** (no scheduled task): An old-fashioned twin-bell alarm clock, asleep: a small knitted blanket is draped half over it and its hands point nowhere in particular. ACCENT: the blanket in sage.
- **folder** (no file): An empty manila folder lying open and flat, with one curl of dust drifting up from it. ACCENT: a sage disc behind it.
- **signpost** (nothing here): A wooden signpost with two blank arrow boards pointing opposite ways and one single question mark floating above it. No writing on the boards. ACCENT: a sage disc behind the post.
- **boat** (no run yet): A paper boat on calm water, with three simple gulls flying overhead. ACCENT: a sage disc low behind the boat, like a sun on the horizon.
