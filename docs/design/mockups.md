# The master mockup

`web/design/mockups.html` draws every screen of the web app in every state, at desktop and phone width, in light and
dark. Open it from the disk. It is the design of the whole app: what is built, and what is approved and planned. A
person reviews the app there, and every change to the UI is drawn there first.

Why one mockup for the whole app: a mockup per feature showed that feature out of its context, and was deleted once
built, so nothing showed the app as a whole. The seeded factory shows only what is built, and only the states its data
happens to hold. One page that holds every state, and that every change keeps current, lets a person look at any state
at any time, and a new design is drawn among the screens it joins.

## Using it

The menu on the left lists the screens by area. Above the screen:

- **the states**: every state the screen can be in, by name, and **All states**, which draws them one under the other;
- **Both**, **Desktop** or **Phone**: the window from 1024 px, the narrow layout at 390 px, or both side by side;
- **Light** or **Dark**.

Each state has an address, `mockups.html#<screen>/<state>` (the state's name in lowercase, words joined by `-`):
`mockups.html#run/waiting-at-a-gate`. An issue or a PR points at a state by its address. Buttons and rows that lead to
another screen open it, so the app can be walked through.

## How it is made

| File | What it is |
| --- | --- |
| `web/design/mockups.html` | The page. It loads the CSS and the scripts in order; a new file of `mockups/` gets its tag there. |
| `web/design/mockups/shell.js` | The registry and the app's frame: the header and tabs from 1024 px, the narrow header and bottom bar at 390 px. Its first comment is the `screen({...})` contract. |
| `web/design/mockups/kit.js` | The app's components as functions that return their HTML: `btn`, `chip`, `table`, `list`, `callout`, `empty`, `dialog`, `sheet`, ... |
| `web/design/mockups/agent-split.js` | Every button that starts a chat (`split`), its menu and the prompt's dialog |
| `web/design/mockups/data.js` | The one invented world (people, projects, tasks, runs, chats), so every screen tells the same story. |
| `web/design/mockups/icons.js` | The app's icons, by the names of `web/src/lib/icons.ts`. |
| `web/design/mockups/<area>.js` | The screens of one area (`inbox.js`, `run-step.js`). |
| `web/design/mockups/page.css` | The mockup's own page: its menu and toolbar, the desktop and phone frames. |
| `web/design/css/` | The app's look, shared with the design page (`index.html`): `tokens.css` (generated from `tokens.json`), `components.css`, `product.css`, and an area's own components in `<area>.css`. |

The scripts are plain JavaScript, loaded by script tags, so the page needs no build and no server. Each area's file is
its own, so changes to different areas never touch the same lines.

A screen is one call: `screen({ id, area, name, note, frame, tab, states, desktop, phone })`. `desktop` and `phone` take
a state's name and return its HTML, built with the kit. A state is named in plain words ("Empty", "Waiting at a gate",
"Public visitor").

## What it holds

- **Every screen**, from sign-in to a run's step.
- **Every state a person can meet**: each status a thing can be in, empty, loading, error, a filter that matches
  nothing, a dialog, menu or sheet open, a form refused, a viewer without the right, a public visitor, a paused project.
- **Both widths for every state**: the narrow layout is designed with the screen, never after it ([The narrow
  layout](patterns.md#the-narrow-layout)).
- **The app's copy**, word for word, and invented names and numbers from `data.js`.
- **The app's components**: the classes of `web/design/css/` translate the components' Tailwind classes, with tokens
  only. A screen uses the kit, so one component looks the same on every screen.

What is not settled yet is not drawn in it: a sketch stays in the conversation until the person approves it.

## Changing the UI

1. **Plan it in the mockup.** A planning session draws the change where it goes: a new screen, a new state, or the
   screen changed in place, at both widths. The person approves it on the page. It is committed with the spec
   ([Planning](../guides/planning.md)).
2. **The issue points at it.** Its `## Approved mockup` names each screen and state it builds by address, with the HTML
   to build ([Writing issues](../guides/issues.md#approved-mockups)).
3. **The task builds it and keeps the two in step.** What the build had to do differently goes into the mockup in the
   same PR, with the reason in the PR. When it merges, the mockup and the app agree.
4. **A change with no plan updates it too.** A fix or a small change to a screen changes the mockup in the same PR.

Nothing in it is deleted once built: the mockup is the reference from then on, beside the components and these pages.

The site is not in it: a page of the site is drawn on its own ([site](../spec/site.md#approved-mockups)).

## Checks

`web/src/mockups.test.ts` (Vitest, run by CI's `web-tests` job) loads the page's scripts as the page does. It fails when
a script of `mockups/` is not loaded, or loaded twice, when two screens share an id, when a screen has no phone view,
when a state throws or prints `undefined`, `NaN` or `[object Object]`, when a link leads to a screen that does not
exist, and when Connect a runner's server commands differ from the app's.

The scripts and the CSS keep the 300-line limit of `scripts/file_lengths.py`; Prettier and ESLint leave `web/design/`
alone.
