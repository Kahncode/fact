# Image prompts (Gemini)

Prompts for the pencil illustrations of fact: the app's empty states (issue #409), the landing page and the logo. One **meta prompt** fixes the style and never changes; each image adds only a short **subject**. Not approved copy; the brand is `docs/brand/README.md`.

## How to use (Gemini app)

1. Open a new chat and paste the **meta prompt** once.
2. For each image send only the subject line from the lists below. Ask for four variants and pick one.
3. If the style drifts, if text appears in the picture, or if the background is not flat, paste the meta prompt again, then re-roll.
4. Save the original, full size, as a PNG or a JPG (the Gemini app saves JPEG, which is fine): `brand/pencil/<name>.jpg`, one folder for every image, whether the app or the landing page shows it, then run `uv run scripts/pencil_masks.py` (`brand/pencil/README.md`). The script measures each image's own background on its border (Gemini's cream varies a little from `#F0ECE1`) and turns it into transparent paper, so a flat background matters more than anything else.

## Meta prompt

```text
You are illustrating for fact, a calm, craft-minded software tool. Every image you make follows this house style exactly. I will give you only a SUBJECT each time; the style below never changes.

MEDIUM
A hand drawing in graphite pencil on warm cream paper, scanned flat. Confident, loose, slightly imperfect linework by a skilled illustrator: lines overshoot corners, a few construction lines are left in, nothing is ruler-straight or perfectly symmetrical. Very light shading: a few hatching strokes and a soft smudge, never filled tone.

PALETTE (three things only)
1. Background: one flat, uniform warm cream (#F0ECE1), edge to edge. No vignette, no gradient, no shadows, no paper edges, no border. A very faint paper grain is fine.
2. Line: graphite grey-black (#2F2E2B), with varying pressure.
3. One accent: a single flat shape in muted sage green (around #5A7560), usually a solid disc behind or beside the subject, slightly off-register as in a risograph print. Use the accent exactly once, as the SUBJECT says. No other colours.

COMPOSITION
Square, 1:1. One scene, centered, a few elements at most, with generous empty space around it (at least 15% margin on every side) so it can be cut out. Side-on or three-quarter view, calm and readable at small size.

TONE
Warm, humane, quietly witty. Calm, never cute, never corporate, never science fiction.

NEVER
Text, letters, numbers, logos, signatures, watermarks, frames or borders. Gradients, glow, neon, 3D, photorealism, digital airbrushing, heavy shading, busy backgrounds, symmetrical clip-art, a stock-icon look. No faces unless the SUBJECT asks for one.

OUTPUT
One image, square. The cream background must be perfectly flat and the accent a single clear green, so the drawing can be separated from them later.
```

What changed from the first logo prompt: it names no other brands (the model copies logos it is told to resemble); it asks for a flat, border-free background and one clear green so the build can separate the pencil and the accent into masks; the accent is the brand's sage, used once, off-register; "risograph" describes only the accent, not the whole image; the drawing is described by how a person draws (overshoot, construction lines) instead of "minimalist"; and the never-list is short and specific.

## Subjects: the app's empty states (#409)

Send each as `SUBJECT: ...`. The first word is the file name.

- **coffee** (nothing needs you): A steaming cup of coffee on a saucer, standing on a plain desk line, with a closed notebook beside it. Three curls of steam rise from the cup. Calm, finished, nothing left to do. ACCENT: the three steam curls in sage; no disc.
- **seedling** (no project yet): A small seedling with two leaves growing out of a simple clay pot, the first day of a garden. ACCENT: a sage disc behind the plant, like a low sun.
- **ticked** (no open task): A sheet of lined paper on a clipboard with five lines, every one with a hand-drawn tick, and a pencil lying across the bottom. ACCENT: the ticks in sage.
- **clock** (no scheduled task): An old-fashioned twin-bell alarm clock, asleep: a small knitted blanket is draped half over it and its hands point nowhere in particular. ACCENT: the blanket in sage.
- **folder** (no file): An empty manila folder lying open and flat, with one curl of dust drifting up from it. ACCENT: a sage disc behind it.
- **signpost** (nothing here): A wooden signpost with two blank arrow boards pointing opposite ways and one single question mark floating above it. No writing on the boards. ACCENT: a sage disc behind the post.
- **boat** (no run yet): A paper boat on calm water, with three simple gulls flying overhead. ACCENT: a sage disc low behind the boat, like a sun on the horizon.

**cups** (below, the landing page's community section) is also the app's: no chat open, or a new one.

## Subjects: the landing page

- **logomark** (the logo, and the template for any daily variant: change only the head, keep the pose): The head and neck of a calm cyborg woman in side profile, facing right. Her face is human and serene, eyes half closed. The back of her skull opens into fine mechanical detail: panel seams, a small circular port where the ear would be, and thin cables flowing back like hair. Very light hatching. ACCENT: a sage disc behind the head like a setting sun, slightly off-centre.
- **factory** ("What it does"): A small brick factory with a sawtooth roof and one tall chimney with a thin curl of smoke, and a short conveyor from its door carrying three small boxes. ACCENT: a sage disc behind the chimney.
- **blueprint** ("Your process is a file"): A plan half unrolled on a table, held down by a pencil and a drawing compass. On the plan, a few boxes joined by arrows, with no writing. ACCENT: the arrows on the plan in sage.
- **desk** ("Lots of work. Few signals"): An engineer's desk seen from the side, with nobody at it: a laptop, a mug, a small plant, an open notebook and a lamp. ACCENT: the plant in sage.
- **tightrope** ("Sounds scary?"): A small figure walking a tightrope between two posts, a cup of coffee in one hand and a balancing pole in the other, perfectly calm. The ground is far below, with no net. ACCENT: a sage disc behind the figure.
- **shepherd** ("Code and agents, together"): A shepherd with a crook, seen from the side, gently herding five round robot sheep (boxy bodies, antenna ears) across a hill. ACCENT: a flat sage hill under them.
- **fork** ("Not happy? Fork it."): A garden fork standing upright in the soil, with a small seedling growing beside it. ACCENT: the seedling's leaves in sage.
- **keys** ("Bring your own key. Bring your own compute."): A robot arm resting its elbow on a table, its hand holding up a large ring of old skeleton keys, as if handing them over. ACCENT: a sage disc behind the keys.
- **selfbuild** ("fact builds itself"): A slender robot arm on a workbench, holding a pencil and drawing a sketch of itself on a sheet of paper; the drawn arm on the paper is half-finished. A few loose sketches lie around. ACCENT: a sage disc behind the arm.
- **cups** (community): Two cups of coffee on a small round table, side by side, steam rising, as if two people had just sat down. ACCENT: a sage disc behind the table.
