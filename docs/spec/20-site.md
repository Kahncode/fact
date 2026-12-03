# The site (sofact.dev)

Planned 1 Dec 2026 (M9). The public website of fact: the landing page first, later features, docs and a blog. Not the app (`app.sofact.dev`, `docs/spec/11-ui-and-notifications.md`) and not the read-only public instance (its own spec). The words on it follow `docs/brand/voice.md`; the look follows the web app's design system (`docs/web/design/DESIGN.md`) plus the site-only flair below.

## Terms

- **Site**: everything on `sofact.dev`, one package, `site/`.
- **Landing page**: `/`, the page that explains fact to someone who has never heard of it.
- **Landing variant**: another landing page for a test (a different hero, another order), at `/lp/<name>`. None yet; the structure leaves room for them.
- **Illustration**: a generated pencil image in the brand style (`docs/brand/image-prompts.md`), made by a person in the Gemini app and committed.
- **Mockup**: an HTML page of the design, in `docs/mockups/<name>/`. An **approved** element of it is passed to the task that builds it (below).

## Where it lives

- **Hosting**: Cloudflare Pages, static. The `sofact.dev` zone is already Cloudflare's (`docs/deploy.md`). The apex serves the site; `app.sofact.dev` is the app; `api.sofact.dev` is the API on the same Railway service (epic #392). A preview URL comes with every pull request, so a change to the site, a self-updating one included, is reviewed on the page.
- **Code**: `site/` in this repository, next to `web/`: Astro (static output, Markdown and MDX content collections, islands only where a component moves), Tailwind, pnpm. It is not part of the Python packages or import-linter. CI's `site` job checks and builds it (lint, types, the signup's tests, `scripts/site_tokens.py --check`, build) on a change under `site/`, to `web/design/tokens.json`, to its scripts (`scripts/site_tokens.py`, `site_paper.py`, `site_facts.py`) or to the logomark; Cloudflare Pages builds and deploys `main` and each pull request's preview itself, once a person connects the Pages project (`site/wrangler.jsonc`). It holds no server code except Cloudflare Pages Functions for the signup.
- **Content apart from layout**: page copy is Markdown or MDX in `site/src/content/`, small facts in `site/src/data/` (YAML or JSON). A rewrite of the copy touches those files only, never components or styles, so its diff is small and a person reviews text.
- **URLs** are namespaced like the app's: a level holds fixed words or one parameter, never both. `/` the landing page, `/features` (planned), `/docs/...`, `/blog/<slug>`, `/lp/<name>`, `/privacy`; the Functions live under `/api/`.

## The landing page

The landing page is about the vision, not the features: fact is not "something that writes code", it is how a team's whole development process runs, with a human steering. Features get a page of their own, later.

Sections in order. The copy of each is a first pass (see "Open for the next planning session"); the purpose and the call to action are decided.

| # | Section | Purpose | Call to action |
| --- | --- | --- | --- |
| 0 | Hero | The lockup (the logomark large, the "fact" wordmark), "A software factory for humans.", the promise to the engineer ("Be the creative engineer you always wanted to be."), the "Needs you" card against a wall of scrolling runs. | **See it for yourself** (the public instance) and **Join the community** (to the last section) |
| 1 | What it does | The whole software development lifecycle as a process: spec, plan, implement, checks, review, ship, learn; many projects and repositories. Shown with the run graph's own widgets. | none |
| 2 | Spec-driven development | You write the specification; fact breaks it into issues and writes the code. Configuration as code: workflows, prompts, checks, schedules and experiments are files in your repository. A real workflow, code beside its graph. | none |
| 3 | Every signal becomes work | Many sources of work: error tracker, bug database, incident reports, customer feedback; software that improves itself. Honest status: GitHub Issues today, Linear next, anything else a small adapter ("yours to add, or ask"). | none |
| 4 | For humans | Built to do a lot and signal only what truly needs you, so the day goes to engineering. Shown as a day's timeline of fact against what asked for you. | none |
| 5 | fact builds itself | The proof: every line written by fact, in public. Figures read from the repository. A real run, red step included. | **See it for yourself**, **Read the code** |
| 6 | Sounds scary? It's because it is. | Say the risk first: agents can be fooled; fact included; it is open, so read and change it. | none |
| 7 | What we do about it | Code and agents together: code is deterministic and guards, agents work in sandboxes with no tracker write token; good engineering practice still belongs to the human. | none |
| 8 | Not happy? Fork it. | Open source, Apache 2.0, free to host, modify and adapt to your own workflows; "If you find it useful, it makes us happy." | **Fork it on GitHub**, the only link; no self-hosting guide, no "Self-host it" |
| 9 | Come watch. Come talk. | The community and the list. | **Join the Discord**; **Keep me posted** (email) |
| | Footer | "Built by Kahncode", privacy, links. | |

Honesty rules for the page (`voice.md`): every claim is true today or says what is missing; a number is read from its source by a script, never typed (`scripts/site_facts.py` writes `site/src/data/facts.json`; a figure it cannot read is left out, never 0, and the page omits it); "software factory" is said once, in the tagline.

## Look

- **Tokens**: the web app's (`web/design/tokens.json`): paper, sage, ink, status colours, one 6 px radius, square chips and buttons (no pills), shadow tokens, Fraunces, DM Sans and JetBrains Mono. The site builds its CSS from the same file, so the two cannot drift. Light only in the first version.
- **Components from the app, as they are**: the run graph's nodes and edges (`fx-node`, `fx-edge`), status chips and dots, the Needs-you callout, buttons at their four levels, key-value and log rows. No hand-drawn touch on data, tables, charts or the graph (`DESIGN.md`, principle 2).
- **Site-only flair**, documented in `site/DESIGN.md` once built:
  - A notebook feel: UI re-renders taped to the page with washi tape, slightly rotated; margin notes in handwriting (Caveat) with hand-drawn arrows; headline words circled by hand. The strokes are rough.js at roughness 2 and bowing 0.8, with a graphite grain mask; they draw themselves when a section scrolls into view, and show finished under `prefers-reduced-motion`.
  - A pencil that follows the cursor and leaves a faint graphite trail (off on touch devices and under `prefers-reduced-motion`).
  - Scroll-drawn pencil lines joining sections.
  - Section edges torn like paper, a faint dot grid and paper grain behind every section.
  - The hero's wall of runs: three columns of scrolling run lines at low contrast behind the card.
  - Illustrations: small generated pencil images that sit in the background of a section, not the hero, never the subject. Drawn as two masks the page fills with tokens (the pencil in `ink`, the accent in `sage`), so they follow the theme and any token change, with no paper square to hide (Illustrations, below).
- **The hero** is the logomark lockup, the headline and the "Needs you" card against the wall of runs. A pencil sketch is never the hero.
- **The logomark** is the generated pencil portrait, drawn the same way as the illustrations: its pencil in `ink`, its disc in `sage`, so it is right on light and dark grounds and in the app and the site alike, with no separate dark version.

## Illustrations

Made by hand in the Gemini app (a Google Workspace plan has no API image quota, and the Gemini API has no free image tier), from one meta prompt (the house style) and one short subject per image (`docs/brand/image-prompts.md`). Automating this through the API belongs with the generated logos (`17-future-ideas.md`) and is not decided.

Every generated pencil image (the logomark, the site's illustrations, the app's empty-state sketches) is a **source**, never shipped: a PNG of three colours, a flat light background, graphite strokes and one green accent, committed under `brand/pencil/` (`logomark.png`, `illustrations/<name>.png`, `sketches/<name>.png`).

- **Masks.** `scripts/pencil_masks.py` splits each source into two masks, white with an alpha channel: `<name>-line.webp` (how strongly each pixel is pencil; pressure and hatching survive as opacity) and `<name>-accent.webp` (how much of it is the accent, whole under the strokes over it). Graphite multiplies what it is drawn on, so a pixel's chromaticity gives the accent under a stroke and its luminance, against what lies under it, the stroke's strength. The masks hold no colour.
- **Where they go.** The logomark's to both the app (`web/public/brand/pencil/`) and the site (`site/src/assets/pencil/`), an illustration's to the site, a sketch's to the app. They are committed beside the code that shows them, in plain git (not LFS), so a site change is always a file under `site/` and a Cloudflare Pages build needs no Python, no LFS and no paths outside `site/`.
- **When they are made.** On the machine that adds or changes a source, before the commit: a pre-commit hook runs the script when a source or the script changes and stops the commit while a mask is out of date. CI runs it with `--check` and fails on a mask that does not match its source. A token change needs no new masks.
- **How a page draws one.** One component in each (React in the app, Astro on the site) stacks two elements masked by the two files (CSS `mask-image`) and fills them with `var(--ink)` and `var(--sage)`, so the image follows the theme at once and any token, a per-section value or a daily variant can colour it. In dark the drawing reads as a negative, light pencil on dark paper, the face and every enclosed area taking the page's own colour; a light-filled face was tried and dropped (its automatic fill left artifacts).

A source whose background is not flat, whose accent is not one clear green, or that holds text is generated again.

## Signup: "Keep me posted"

A list of people who want news, not a waitlist and not an account.

- The form posts to a Cloudflare Pages Function (`/api/subscribe`). It checks the address, sends one confirmation email through Resend with a signed link (an HMAC of the address and an expiry 48 hours on, no database), and `/api/confirm` verifies the link and adds the address as a contact of the Resend audience; a contact that had unsubscribed is put back. Double opt-in, so nobody is added by someone else.
- A filled honeypot field is answered as sent and mails nothing. The same address gets one mail an hour: a per-address mark in the Cache API, a brake on repeats, not a guarantee (kept per Cloudflare location, a no-op on `*.pages.dev` previews).
- Resend holds the data. The free marketing plan covers 1,000 contacts; beyond that the list is exported and moved, nothing else depends on it. Secrets (`SUBSCRIBE_SECRET`, `RESEND_API_KEY`, `RESEND_AUDIENCE_ID`) are Pages environment variables, never in the repository (`site/README.md`).
- Wording: "Keep me posted" on the button; "Tell me when it opens" for hosted access once sign-ups exist. Never "waitlist".
- A **privacy page** (`/privacy`) says what is kept (the address and when it was confirmed), by whom (Resend, Cloudflare), for what (news of fact, and access to the hosted service when it opens), for how long, and how to leave (an unsubscribe link in every mail; deletion on request). Who runs the list and how to reach them come from `site/src/data/links.yaml` (`controller_name`, `privacy_contact`); the live build (`SITE_ENV=production`) fails while either is empty. A person reviews the text before the site goes live.

## Docs (decided, not built)

One site, one design: documentation lives under `/docs/` on `sofact.dev`, not on a subdomain.

- **REST API reference**: Redoc rendered from the committed `api/openapi.json`.
- **SDK reference**: generated from the docstrings of the public `fact.sdk` names and from `sdk/api-snapshot.json` (names, signatures, the JSON schemas of `.fact/project.yaml` and schedules), written as Markdown pages by a script; the generator is chosen when it is built (mkdocstrings or Sphinx autodoc style), the output feeds Astro Starlight.
- **Guides** (docs for humans): written by hand, built on real workflow files pulled in at build time so an example cannot drift; each example is checked by `fact-check`.
- **Docs for agents**: plain Markdown pages under `/docs/agents/`, `/llms.txt` and one `/llms-full.txt` bundling the reference, the authoring rules and the examples; the same material as the `repair` prompt's `$sdk_api` (`06-workflow-authoring.md`).
- A scheduled task regenerates the reference when the SDK snapshot changes.

## The page rewrites itself

A scheduled task (`.fact/schedules/`, `12-integrations.md`) runs fact on its own site: it rereads the repository, the brand rules and `docs/brand/image-prompts.md`, refreshes the numbers and the copy in `site/src/content/` and `site/src/data/`, and opens a pull request with its preview. It is meant for minor releases: it compares the fact version with the one recorded in the site's data and ends `nothing_to_do` when the minor is the same. Numbers come from the script that reads them; the task never types one. A full regeneration is the goal; auto-merge only for the numbers, once a few have gone through under review. It never changes components, styles or illustrations.

## Approved mockups go to the task

A design that has been looked at and approved is not described again in a task: the task gets the HTML.

- The mockup is committed under `docs/mockups/<name>/` (`docs/mockups/README.md`); the approved elements carry `data-approved="<what is approved>"` (layout, copy, behaviour) in the HTML.
- The task names the file and the elements in an `## Approved mockup` section (`docs/agents/issue-tracker.md`) and must reproduce them: the same markup, classes and styles, translated into the site's components, with the same copy where the copy is approved. A difference needs a stated reason in the PR.
- An element not marked approved is a sketch; the task may choose.

A mockup is temporary: it is committed with the spec so the tasks can carry its HTML, and the last task of the epic deletes it once the page is built, so it cannot go stale beside the site (the components and `site/DESIGN.md` are the reference after that).

The landing page is built; its mockup is deleted and `site/DESIGN.md` is the reference.

## Open for the next planning session

The final copy, section by section, with the person: grill each section against `voice.md`'s three checks.

1. **Hero lede and line**: "Be the creative engineer you always wanted to be." is kept for now; the lede under it; whether the second CTA says "Join the community".
2. **What it does**: the lifecycle named without saying "software factory"; how big a claim is true today (multi-repository, many projects) and which stages are real (spec to plan is the planner, "learn" is the learn step).
3. **Spec-driven development**: what "you write the spec, fact breaks it into issues" shows today (the planner and Apply, `08-planning.md`) and what is only planned.
4. **Every signal becomes work**: which sources to name (Sentry, bug trackers, incident systems, customer feedback) and how to say "not yet" without apology; the self-improvement claim ("checks that the fix held") must match what exists.
5. **For humans**, **scary** and **what we do about it**: the claims about sandboxes, tracker tokens and checks, each checked against `docs/spec/14-dogfooding-and-safety.md`.
6. **Numbers**: the proof section shows days since the first commit, commits on `main` and merged PRs by fact (`scripts/site_facts.py`); cost and tokens wait for the public instance.
7. **Feature page**: whether it exists at launch, and what is on it.
8. **Dark theme** for the site (the pencil images already follow it: Illustrations).
9. **Landing variants**: whether the first test is planned, and how it is measured.

Not in scope here: the read-only public instance (its own spec), the features page, the docs site, making the app's UI call a different origin than the API, automating illustrations through the Gemini API.
