# Image prompts

The prompts for every pencil image of fact: the logomark, the landing page's illustrations and the app's empty-state
sketches. This file is the only copy of the prompts, and it is enough to regenerate the whole set with a newer model.
What happens to an image afterward is in `brand/pencil/README.md`; the brand is `docs/brand/README.md`.

**Version 1** (Dec 2026) was made in the Gemini app.

## Regenerate an image, or all of them

1. Open a new chat and paste the **meta prompt** once.
2. Send one **subject**, as `SUBJECT: ...`. Ask for four variants and pick one.
3. Save the original, full size, over the old one in `brand/pencil/`, as `<name>.jpg` or `<name>.png`. Keep one file per
   name: delete the old one if the extension changed.
4. Run `uv run scripts/pencil_masks.py` and look at the result in the app or on the site, in light and dark.
5. Commit the source with its masks.

For the whole set, start with **logomark**, then **keys**: they decide how the android looks. Then make **tightrope**
and **shepherd**, and the rest in any order. If the style drifts, paste the meta prompt again in a new chat.

**Re-roll when** the background is not flat, the accent is not one solid, clear green, or there is text in the picture.
The script measures the background on the image's border and finds the accent by its hue, so an uneven green leaves
blotches in the mask.

## Meta prompt

```text
You are illustrating for fact, a calm, craft-minded software tool. Every image you make follows this house style exactly. I will give you only a SUBJECT each time; the style below never changes.

MEDIUM
A hand drawing in graphite pencil on warm cream paper, scanned flat. Confident, loose, slightly imperfect linework by a skilled illustrator: lines overshoot corners, a few construction lines are left in, nothing is ruler-straight or perfectly symmetrical. Very light shading: a few hatching strokes and a soft smudge, never filled tone.

PALETTE (three things only)
1. Background: one flat, uniform warm cream (#F0ECE1), edge to edge. No vignette, no gradient, no shadows, no paper edges, no border. A very faint paper grain is fine.
2. Line: graphite grey-black (#2F2E2B), with varying pressure.
3. One accent: a single flat shape in muted sage green (around #5A7560), usually a solid disc behind or beside the subject, slightly off-register as in a risograph print. Use the accent exactly once, as the SUBJECT says, solid and even from edge to edge, with no texture or shading. No other colors.

COMPOSITION
Square, 1:1. One scene, centered, a few elements at most, with generous empty space around it (at least 15% margin on every side) so it can be cut out. Side-on or three-quarter view, calm and readable at small size.

TONE
Warm, humane, quietly witty. Calm, never cute, never corporate, never science fiction.

NEVER
Text, letters, numbers, logos, signatures, watermarks, frames or borders. Gradients, glow, neon, 3D, photorealism, digital airbrushing, heavy shading, busy backgrounds, symmetrical clip-art, a stock-icon look. No faces unless the SUBJECT asks for one.

OUTPUT
One image, square. The cream background must be perfectly flat and the accent a single clear green, so the drawing can be separated from them later.
```

## Subjects: the android

The same machine in four images. Say how it is built: from "a small figure" alone, the model drew a woman with her hair
in a bun.

- **logomark** (the logo, and the template for any daily variant: change only the head, keep the pose): The head and
  neck of a calm cyborg woman in side profile, facing right. Her face is human and serene, eyes half closed. The back of
  her skull opens into fine mechanical detail: panel seams, a small circular port where the ear would be, and thin
  cables flowing back like hair. Very light hatching. ACCENT: a sage disc behind the head like a setting sun, slightly
  off-center.
- **keys** ("Bring your own key. Bring your own compute."): A robot arm resting its elbow on a table, its hand holding
  up a large ring of old skeleton keys, as if handing them over. ACCENT: a sage disc behind the keys.
- **tightrope** ("Sounds scary?"): A slender robot walking a tightrope between two wooden posts, a cup of coffee in one
  hand and a long balancing pole in the other, perfectly calm. The ground is far below, with no net. The robot is an
  original design: smooth, pale shell plates with clean seams; gaps at the neck, waist, elbows and knees showing bundled
  cables; round disc pivots at the elbows and knees; a smooth head with a blank face plate, a round port at the ear and
  a few thin cables at the back; a flat chest plate and a straight torso; no hair, no clothes. ACCENT: a sage disc
  behind the robot.
- **shepherd** ("Code and agents, together"): A slender robot shepherd with a crook, seen from the side, gently herding
  five round robot sheep (boxy heads, antenna ears) across a hill. The robot is an original design: smooth, pale shell
  plates with clean seams; gaps at the neck, waist, elbows and knees showing bundled cables; round disc pivots at the
  elbows and knees; a smooth head with a blank face plate, a round port at the ear and a few thin cables at the back; a
  flat chest plate and a straight torso; no hair, no clothes. ACCENT: a flat sage hill under them.

## Subjects: the landing page

- **factory** ("What it does"): A small brick factory with a sawtooth roof and one tall chimney with a thin curl of
  smoke, and a short conveyor from its door carrying three small boxes. ACCENT: a sage disc behind the chimney.
- **blueprint** ("Your process is a file"): A plan half unrolled on a table, held down by a pencil and a drawing
  compass. On the plan, a few boxes joined by arrows, with no writing. ACCENT: the arrows on the plan in sage.
- **desk** ("Lots of work. Few signals"): An engineer's desk seen from the side, with nobody at it: a laptop, a mug, a
  small plant, an open notebook and a lamp. ACCENT: the plant in sage.
- **fork** ("Not happy? Fork it."): A garden fork standing upright in the soil, with a small seedling growing beside it.
  ACCENT: the seedling's leaves in sage.
- **selfbuild** ("fact builds itself"): A slender robot arm on a workbench, holding a pencil and drawing a sketch of
  itself on a sheet of paper; the drawn arm on the paper is half-finished. A few loose sketches lie around. ACCENT: a
  sage disc behind the arm.
- **cups** (community): Two cups of coffee on a small round table, side by side, steam rising, as if two people had just
  sat down. ACCENT: a sage disc behind the table.

**cups** is also the app's: no chat open, or a new one.

## Subjects: the app's empty states

- **coffee** (nothing needs you): A steaming cup of coffee on a saucer, standing on a plain desk line, with a closed
  notebook beside it. Three curls of steam rise from the cup. Calm, finished, nothing left to do. ACCENT: the three
  steam curls in sage; no disc.
- **seedling** (no project yet): A small seedling with two leaves growing out of a simple clay pot, the first day of a
  garden. ACCENT: a sage disc behind the plant, like a low sun.
- **ticked** (no open task): A sheet of lined paper on a clipboard with five lines, every one with a hand-drawn tick,
  and a pencil lying across the bottom. ACCENT: the ticks in sage.
- **clock** (no scheduled task): An old-fashioned twin-bell alarm clock, asleep: a small knitted blanket is draped half
  over it and its hands point nowhere in particular. ACCENT: the blanket in sage.
- **folder** (no file): An empty manila folder lying open and flat, with one curl of dust drifting up from it. ACCENT: a
  sage disc behind it.
- **signpost** (nothing here): A wooden signpost with two blank arrow boards pointing opposite ways and one single
  question mark floating above it. No writing on the boards. ACCENT: a sage disc behind the post.
- **boat** (no run yet): A paper boat on calm water, with three simple gulls flying overhead. ACCENT: a sage disc low
  behind the boat, like a sun on the horizon.

## Change one thing in an image

Version 1 of **tightrope** and **shepherd** was made this way, from earlier drawings. Open a new chat with no meta
prompt, attach only that image, and send:

```text
Edit this pencil drawing of mine. Keep <everything that stays, listed> as they are. Change only <the one thing>.

<How the new thing looks.>

Same pencil style, same flat cream background.
```

Avoid "redraw this image exactly" with several images attached: Gemini refused that, citing the interests of third-party
content providers.
