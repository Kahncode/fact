# The site (sofact.dev)

Planned 1 Dec 2026 (M9). The public website of fact: the landing page first, later features, docs and a blog. Not the app (`app.sofact.dev`, `docs/spec/11-ui-and-notifications.md`) and not a public project on the hosted factory (`19-cloud.md`, Auth). Until fact's own project is one, the site shows [the demo](#the-demo). The words on it follow `docs/brand/voice.md`; the look follows the web app's design system (`docs/web/design/DESIGN.md`) plus the site-only flair below.

## Terms

- **Site**: everything on `sofact.dev`, one package, `site/`.
- **Landing page**: `/`, the page that explains fact to someone who has never heard of it.
- **Landing variant**: another landing page for a test (a different hero, another order), at `/lp/<name>`. None yet; the structure leaves room for them.
- **Demo**: `demo.sofact.dev`, fact's UI, read only, on a **demo snapshot**: a static copy of the project `fact` at one moment (The demo, below).
- **Illustration**: a generated pencil image in the brand style (`docs/brand/image-prompts.md`), made by a person in the Gemini app and committed.
- **Mockup**: an HTML page of the design, in `docs/mockups/<name>/`. An **approved** element of it is passed to the task that builds it (below).

## Where it lives

- **Hosting**: Cloudflare Workers with static assets: the static build, and a Worker only for `/api/`. The `sofact.dev` zone is already Cloudflare's (`docs/deploy.md`). The apex serves the site; `app.sofact.dev` is the app; `api.sofact.dev` is the API on the same Railway service (epic #392). A preview URL comes with every pull request, so a change to the site, a self-updating one included, is reviewed on the page.
- **Code**: `site/` in this repository, next to `web/`: Astro (static output, Markdown and MDX content collections, islands only where a component moves), Tailwind, pnpm. It is not part of the Python packages or import-linter. CI's `site` job checks and builds it (lint, types, the signup's tests, `scripts/site_tokens.py --check`, build) on a change under `site/` (the images' masks included), to `web/design/tokens.json` or to its scripts (`scripts/site_tokens.py`, `site_facts.py`); Cloudflare's Workers Builds builds and deploys `main` and uploads each pull request's preview itself, once a person connects the Worker (`site/wrangler.jsonc`, `site/README.md`, Hosting). It holds no server code except the Worker that answers the signup and the live figures (`site/src/worker.ts`).
- **Content apart from layout**: page copy is Markdown or MDX in `site/src/content/`, small facts in `site/src/data/` (YAML or JSON). A rewrite of the copy touches those files only, never components or styles, so its diff is small and a person reviews text.
- **URLs** are namespaced like the app's: a level holds fixed words or one parameter, never both. `/` the landing page, `/features` (planned), `/docs/...`, `/blog/<slug>`, `/lp/<name>`, `/privacy`, `/sponsor`; the Functions live under `/api/`.

## The landing page

The landing page is about the vision, not the features: fact is not "something that writes code", it is how a team's whole development process runs, with a human steering. Features get a page of their own, later.

Sections in order. The copy of each is a first pass (see "Open for the next planning session"); the purpose and the call to action are decided.

| # | Section | Purpose | Call to action |
| --- | --- | --- | --- |
| 0 | Hero | The lockup (the logomark large, the "fact" wordmark), "A software factory for humans.", the promise to the engineer (you specify, architect, steer and decide; "Be the creative engineer you always wanted to be."), two "Needs you" cards (an agent's question, a change waiting for review; never a red CI) toward the right edge, against a wall of runs scrolling in step; the hero is wider than the other sections. Under the buttons, one line beside a "Private beta" stamp: "Hosted fact is in private beta. Join our community to hear more.", with no link of its own, as **Keep me posted** is right above it. A shared link says the same: the headline, the lede word for word, and a picture of both with the logomark (`site/src/assets/share.png`, drawn by `brand/share.html`). No top navigation and no margin note. | **See it for yourself** (the demo) and **Keep me posted** (to the last section) |
| 1 | fact does the work. You make the calls. | Built to do a lot and signal only what truly needs you, so the day goes to engineering; how much it gets through: "the sky is the limit", said plainly, with no ceiling named. Shown as the desk illustration with a day's timeline over its lower margin, the copy alone beside them, of fact against what asked for you; the margin note says the rest of the day is engineering, never that you stop working. Right under the hero: it is the point of the page. | none |
| 2 | What it does | fact automates the whole development process (plan, implement, checks, review, ship, learn; many projects and repositories), and the process is yours to change: stages, where a human is asked, the model per step. Shown with the run graph's own widgets, captioned in handwriting "What will your loop look like?", the factory illustration behind the heading's right side. | none |
| 3 | Full control: bring your own key and machines | Bring your own model key or subscription and your own compute (laptop or servers): the jobs run on your machines and fact never sees your secrets; pay what fact costs plus a tip; an all-inclusive offer at a fair price later, stamped "soon". An illustration on the right (`keys`). A major design point, so right after what it does. | none |
| 4 | Integrations | Plug it in: work from issues, error reports, incident alerts, user feedback, Slack, through to a merged pull request; the common integrations built by us, the API for your own. Each source card stamped: GitHub Issues today, Slack and Linear soon, errors, incidents and user feedback yours. | none |
| 5 | Config as code | The factory is code: workflows, prompts, checks, schedules and experiments are files in your repository, reviewed and versioned; a merged change runs within the minute. A real workflow, code beside its graph. | none |
| 6 | A process that improves itself | Every run measured (every step, token and dollar); experiment on your own workflows and benchmark them on your real work; agents analyse and suggest improvements. Never "wall time", and not the learn step (section 2 shows it). Shown as the workflow dashboard's chart: a cost per run's daily median over its half-of-the-runs band, falling with each version mark, sample data. No illustration. | none |
| 7 | Sounds scary? It's because it is. | Say the risk first: agents are taking over the world; fact runs them by the dozen through more tasks than you could read, and the question is how you stay in control of them. Not prompt injection. | none |
| 8 | Fighting AI slop | Harness the harnesses: unchecked agents leave code nobody can maintain, and architecture and maintainability are where models are weak and the engineer matters; fact gives the tools to watch, control and steer. Four cards: the same process every time, no vendor lock-in (any harness, several, against each other), seeing where quality goes (scorers and benchmarks), you set the bar (review gates, quality control, checks). | none |
| 9 | fact builds itself | The proof: fact is built with fact, in public. Figures read from the repository (days since the first commit, commits on `main`), up to date when the page opens: the days from the date, the commits from the Worker (`GET /api/figures`, read from GitHub and kept ten minutes), the built figures standing in when it has no answer. The calls to action come before the figures; beside them the self-building arm illustration alone, no UI re-render. | **See it for yourself**, **Read the code** |
| 10 | Not happy? Fork it. | Open source (the licence is not named in the copy), free to host, modify and adapt to your own workflows; "If you find it useful, it makes us happy." | Two: **Fork it on GitHub** (primary) and a quiet **Sponsor** (secondary) to `/sponsor`, hidden until a donation link is set; no self-hosting guide, no "Self-host it" |
| 11 | Get in touch. | The community and the list (release notes and blog posts, and news of the hosted factory, which is in private beta: a person lets people in by hand, and the list is how to hear about it); one line inviting questions, suggestions and criticism. | One card, "Keep me posted", in two parts: by email (**Keep me posted**) and on Discord (a line on what it is for, then **Join the Discord**) |
| | Footer | "Built by Kahncode", privacy, links: `fact · GitHub · Sponsor · Discord · Docs · Privacy`, each only once its link is set, Sponsor once a donation link is. | |

Honesty rules for the page (`voice.md`): every claim is true today or says what is missing; a feature not built yet is shown with a "soon" stamp (today the Slack and Linear cards and the all-inclusive offer); a number is read from its source by a script, never typed (`scripts/site_facts.py` writes `site/src/data/facts.json`; a figure it cannot read is left out, never 0, and the page omits it); "software factory" is said once, in the tagline.

## The demo

`demo.sofact.dev`, where "See it for yourself" goes (16 Dec 2026): fact's own UI on a **demo snapshot**, a static copy of the project `fact` at one moment, read only, no account. It stands in for the public instance while the factory that builds fact runs on a person's machine; once that work runs on the hosted factory and the project is public there, the link moves to it and the demo goes away. It is not the seeded factory (`scripts/seeded_factory.py`), which stays as it is for reviewing the UI's states.

Why a snapshot and not sample data: the repository behind it is real and public, so every issue and pull request it links to opens, and "fact builds itself" is what the visitor sees.

- **Making one.** `scripts/demo_snapshot.py` runs on the factory's machine and writes a bundle (a SQLite database and an artifact folder), never in git. It works on a copy taken through a read-only connection and never writes to the factory's `data_dir`, so the factory keeps running.
- **What it keeps.** The project `fact` alone: its runs, steps, outputs, conversations, notifications, tasks, what its Improve tab reads (benchmark tasks, their runs and points, exposures, scores and scorers; dropped with a run left out), and its runs' logs and transcripts. Users, sessions, tokens, the audit log, webhook deliveries, runner and pool rows and the factory project are left out: a table is kept because it is listed, so a new table is left out until someone lists it.
- **One moment.** The snapshot is the project as it was at a given time, an option of the script (first one: 13 Dec 2026, 05:30 UTC, when runs were going, three waited on a person and the queue was long). Whatever started later is cut; a run, step or notification still open then is open again. Old task labels were not recorded, so the queue is rebuilt: a task whose first run started after the moment is ready.
- **Edited, and said so.** An edits file in the repository lists the runs left out and the runs staged to show a state the moment lacks. Runs are left out only for mishaps that say nothing about a real project (fact breaking because fact was changing it, a Claude limit or outage); an ordinary failure stays. Days on which no run was going are removed by moving everything before them forward (what else happened on one, such as a task filed, moves to the next day kept), so the charts have no gaps. A merge older than the record of how a change set merged is recorded as auto merged when no one acted on its run, by the rule Insights' "No human action" uses, else Insights would count it as a human review.
- **Scrubbed twice.** While copying, over every text column and file: secrets by the rules fact already applies (`fact.core.secrets`, betterleaks), plus the machine's paths, user name and emails; a file betterleaks finds something in is left out whole. Then the finished bundle is scanned again from scratch, and any finding means no bundle. The script reports what it removed, and a person looks at the result in a local preview before it is uploaded: what was published cannot be recalled.
- **A frozen clock.** The server and the page both take the snapshot's moment as now, so "2 hours ago", a running step's time and "last 7 days" never age. A snapshot is replaced only when someone wants a better one.
- **Read only, twice.** The project is public and the visitor anonymous (`11-ui-and-notifications.md`, Public view), and the demo's server also refuses every method but GET and HEAD. It holds no secret, calls neither GitHub nor Temporal, and has no sign-in: `/` and `/login` open the project. A chat open at the moment still lists and opens: its live state, which only Temporal knows, is left unread, and the chat shows its conversation and plan without it. The banner replaces the public view's: "Demo: a static snapshot of fact building fact, edited to show every state. Read only.", with a link to `sofact.dev`.
- **Hosting.** One service in a Railway environment of its own, `demo`, of the `fact` project, made empty, never duplicated from `production` (a duplicate copies its variables): Railway isolates each environment's private network, so the demo cannot reach production's Temporal. The bundle sits on the service's volume; no Supabase, no bucket. It is deployed by hand, code and snapshot together, and is not in `.railway/railway.py`, which describes `production` (`docs/deploy.md`).

## Look

- **Tokens**: the web app's (`web/design/tokens.json`): paper, sage, ink, status colours, one 6 px radius, square chips and buttons (no pills), shadow tokens, Fraunces, DM Sans and JetBrains Mono. The site builds its CSS from the same file, so the two cannot drift. Light only in the first version.
- **Components from the app, as they are**: the run graph's nodes and edges (`fx-node`, `fx-edge`), status chips and dots, the Needs-you callout, buttons at their four levels, key-value and log rows. No hand-drawn touch on data, tables, charts or the graph (`DESIGN.md`, principle 2).
- **Site-only flair**, documented in `site/DESIGN.md` once built:
  - A notebook feel: UI re-renders taped to the page with washi tape, slightly rotated; margin notes in handwriting (Caveat) with hand-drawn arrows; a few headline words marked like a notebook's: an underline, a double underline or emphasis ticks, on some titles, not all. The strokes are rough.js at roughness 2 and bowing 0.8, with a graphite grain mask; they draw themselves when a section scrolls into view, and show finished under `prefers-reduced-motion`.
  - Scroll-drawn pencil lines joining sections.
  - Section edges torn like paper, a faint dot grid and paper grain behind every section.
  - The hero's wall of runs: columns of run lines (as many as the hero's right side fits, fading at its left edge) scrolling in step at low contrast behind the cards.
  - Illustrations: generated pencil images shown large beside a section's copy on a wide screen and as a small doodle in the section's corner on a phone; not the hero, never the subject. Drawn as two masks the page fills with tokens (the pencil in `ink`, the accent in `sage`), so they follow the theme and any token change, with no paper square to hide (Illustrations, below).
- **The hero** is the logomark lockup, the headline and the "Needs you" cards against the wall of runs. A pencil sketch is never the hero.
- **The logomark** is the generated pencil portrait, drawn the same way as the illustrations: its pencil in `ink`, its disc in `sage`, so it is right on light and dark grounds and in the app and the site alike, with no separate dark version.

## Illustrations

Made by hand in the Gemini app (a Google Workspace plan has no API image quota, and the Gemini API has no free image tier), from one meta prompt (the house style) and one short subject per image (`docs/brand/image-prompts.md`). Automating this through the API belongs with the generated logos (`17-future-ideas.md`) and is not decided.

Every generated pencil image (the logomark, the site's illustrations, the app's empty-state sketches) is a **source**, never shipped: a PNG of three colours, a flat light background, graphite strokes and one green accent, committed in one folder, `brand/pencil/<name>.png` (or `.jpg`), its name unique across all of them. Every image gets the same treatment, whatever shows it.

- **Masks.** `scripts/pencil_masks.py` splits each source into two masks, white with an alpha channel: `<name>-line.webp` (how strongly each pixel is pencil; pressure and hatching survive as opacity) and `<name>-accent.webp` (how much of it is the accent, whole under the strokes over it). Graphite multiplies what it is drawn on, so a pixel's chromaticity gives the accent under a stroke and its luminance, against what lies under it, the stroke's strength. The masks hold no colour.
- **Framed.** Each mask is cut to the drawing plus a thin margin (3% of its longest side), as the generated canvas carries wide empty margins of no reliable size, and its longest side is at most 1200 px. A page fits it whole in its box and centres it (`mask-size: contain`), so the drawing touches the box on its longer side and no layout works around empty canvas.
- **Where they go.** Every image's masks to both the app (`web/public/brand/pencil/`) and the site (`site/src/assets/pencil/`), so either can show any image. They are committed beside the code that shows them, in git LFS like every image, so regenerating them does not grow the repository's history for good. Every build that uses them gets the real files, whether or not its checkout fetched LFS: it checks out with LFS (CI's `site` job) or fills the pointers itself from GitHub's LFS batch API, each checked against its size and SHA-256 (the site's `prebuild`, `site/scripts/lfs-fetch.ts`, so a Cloudflare build still needs no Python and no paths outside `site/`; the api image's `lfs` stage, `deploy/api/lfs_fetch.py`).
- **When they are made.** On the machine that adds or changes a source, before the commit: a pre-commit hook runs the script when a source or the script changes and stops the commit while a mask is out of date. CI runs it with `--check` and fails on a mask that does not match its source. A token change needs no new masks.
- **How a page draws one.** One component in each (React in the app, Astro on the site) stacks two elements masked by the two files (CSS `mask-image`) and fills them with `var(--ink)` and `var(--sage)`, so the image follows the theme at once and any token, a per-section value or a daily variant can colour it. In dark the drawing reads as a negative, light pencil on dark paper, the face and every enclosed area taking the page's own colour; a light-filled face was tried and dropped (its automatic fill left artifacts).

A source whose background is not flat, whose accent is not one clear green, or that holds text is generated again.

## Signup: "Keep me posted"

A list of people who want news, not a waitlist and not an account.

- The form posts to the site's Worker (`/api/subscribe`). It checks the address, sends one confirmation email through Resend with a signed link (an HMAC of the address and an expiry 48 hours on, no database), and `/api/confirm` verifies the link and adds the address as a contact of the Resend audience; a contact that had unsubscribed is put back. Double opt-in, so nobody is added by someone else.
- A filled honeypot field is answered as sent and mails nothing. The same address gets one mail an hour: a per-address mark in the Cache API, a brake on repeats, not a guarantee (kept per Cloudflare location, a no-op on `*.workers.dev` previews).
- Resend holds the data. The free marketing plan covers 1,000 contacts; beyond that the list is exported and moved, nothing else depends on it. Secrets (`SUBSCRIBE_SECRET`, `RESEND_API_KEY`, `RESEND_AUDIENCE_ID`) are the Worker's secrets, never in the repository (`site/README.md`).
- Wording: "Keep me posted" on the button; "Tell me when it opens" for hosted access once sign-ups exist. Never "waitlist". The private beta is copy only: the form asks nothing about it.
- A **privacy page** (`/privacy`) says what is kept (the address and when it was confirmed), by whom (Resend, Cloudflare), for what (news of fact, and access to the hosted service when it opens), for how long, and how to leave (an unsubscribe link in every mail; deletion on request). Who runs the list and how to reach them come from `site/src/data/links.yaml` (`controller_name`, `privacy_contact`); the live build (`SITE_ENV=production`) fails while either is empty. A person reviews the text before the site goes live.
- A **sponsor page** (`/sponsor`) lists the ways to donate, GitHub Sponsors (monthly or one-time) and Ko-fi (one-time, no account), one card and button each, its copy in `site/src/content/sponsor.md`. A card shows only once its link in `site/src/data/links.yaml` (`github_sponsors`, `kofi`) is set; with neither set the build writes no `/sponsor` page and hides the Sponsor button and footer link that lead to it (`sponsoring` in `site/src/lib/copy.ts`). Nothing else on the page asks for sponsors.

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
3. **Config as code** and **A process that improves itself**: how far the experiments claim goes before the public instance can show a real before and after.
4. **Every signal becomes work**: which sources to name (Sentry, bug trackers, incident systems, customer feedback) and how to say "not yet" without apology; the self-improvement claim ("checks that the fix held") must match what exists.
5. **For humans**, **scary** and **what we do about it**: the claims about sandboxes, tracker tokens and checks, each checked against `docs/spec/14-dogfooding-and-safety.md`.
6. **Numbers**: the proof section shows days since the first commit, commits on `main` and merged pull requests (`scripts/site_facts.py`); cost and tokens wait for the public instance.
7. **Feature page**: whether it exists at launch, and what is on it.
8. **Dark theme** for the site (the pencil images already follow it: Illustrations).
9. **Landing variants**: whether the first test is planned, and how it is measured.

Not in scope here: the read-only public instance (its own spec), the features page, the docs site, making the app's UI call a different origin than the API, automating illustrations through the Gemini API.
