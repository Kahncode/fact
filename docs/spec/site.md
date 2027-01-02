# The site

The public website of fact, `sofact.dev`: the landing page first, then features, docs and a blog. This page covers where
it lives, its look, the signup, the sponsor page, the docs and how it rewrites itself. The sections and copy are in [The
landing page](landing-page.md), and the live example is fact's own [public project](access.md#public-projects).

The site is not the app, which is at `app.sofact.dev`, and not a public project on the hosted factory.

The words on it follow [the brand voice](../brand/voice.md). The look follows the app's [design
system](../design/README.md) plus the site-only flair below.

## Terms

- **Site**: everything on `sofact.dev`, one package, `site/`.
- **Landing page**: `/`, the page that explains fact to someone who has never heard of it.
- **Landing variant**: another landing page for a test (a different hero, another order), at `/lp/<name>`.
- **Illustration**: a generated pencil image in the brand style.

## Where it lives

**Hosting.** Cloudflare Workers with static assets: the static build, and a Worker only for `/api/`. The `sofact.dev`
zone is already Cloudflare's, and Cloudflare Pages is no longer developed.

The apex serves the site, `app.sofact.dev` the app, and `api.sofact.dev` the API on the app's service.

**Code.** `site/` in this repository, next to `web/`: Astro with static output, Markdown and MDX content collections,
islands only where a component moves, Tailwind and pnpm. It is not part of the Python packages.

**Build.** CI checks and builds the site on a change to it, to the design tokens or to its scripts. Cloudflare builds
and deploys `main` itself.

Every pull request gets a preview URL, so a change to the site, one it made to itself included, is reviewed on the page.

It holds no server code except the Worker that answers the signup.

### Content apart from layout

Page copy is Markdown or MDX in `site/src/content/`, and small facts are data files in `site/src/data/`. A rewrite of
the copy touches those files only, never components or styles, so its diff is small and a person reviews text.

### URLs

They are [namespaced like the app's](../adr/2026-11-30-urls-are-namespaced-never-reserved.md): a level holds fixed words
or one parameter, never both.

| Path | Page |
| --- | --- |
| `/` | The landing page |
| `/features` | The features |
| `/docs/...` | The docs |
| `/blog/<slug>` | A blog post |
| `/lp/<name>` | A landing variant |
| `/privacy`, `/sponsor` | Below |
| `/api/...` | The Worker |

## Look

**Tokens** are the app's: the site builds its CSS from `web/design/tokens.json`, so the two cannot drift. The site is
light only.

**Components come from the app as they are**: the run graph's nodes and edges, status chips and dots, the Needs you
callout, the four levels of buttons, key-value and log rows. No hand-drawn touch goes on data, tables, charts or the
graph.

**The site-only flair** is documented beside the code, in `site/DESIGN.md`:

- A notebook feel. UI re-renders are taped to the page with washi tape, slightly rotated. Margin notes are in
  handwriting, with hand-drawn arrows. A few headline words are marked as in a notebook (an underline, a double
  underline, emphasis ticks), on some titles, not all.
- Pencil strokes draw themselves when a section scrolls into view, and show finished under `prefers-reduced-motion`.
  Scroll-drawn pencil lines join sections.
- Section edges are torn like paper, over a faint dot grid and paper grain.
- The hero's wall of runs: columns of run lines scrolling in step, at low contrast, behind the cards.

**Illustrations** are large beside a section's copy on a wide screen. On a phone they sit in the section's top-right
corner, large enough to read, with the text running round them and never under them. An illustration is never the hero
and never the subject.

They and the logomark are drawn as masks the page fills with tokens, so they follow the theme and any token change. How
they are made and drawn is in [Pencil images](../design/pencil-images.md).

## Signup

"Keep me posted" is a list of people who want news. It is not a waitlist and not an account.

1. The form posts to the site's Worker, `/api/subscribe`, which checks the address and sends one confirmation email
   through Resend.
2. The email's link is signed: an HMAC of the address and an expiry 48 hours on, with no database.
3. `/api/confirm` verifies the link and adds the address as a contact of the Resend audience. A contact that had
   unsubscribed is put back.
4. The person lands on a page of its own, `/subscribe/confirmed/`, which says they are on the list. A refused link gets
   its own page too.

The double opt-in means nobody is added by someone else.

A filled honeypot field is answered as sent and mails nothing.

The same address gets one mail an hour. The mark is kept in Cloudflare's cache, per location, so it is a brake on
repeats and not a guarantee.

Resend holds the data. Its free marketing plan covers 1,000 contacts. Beyond that the list is exported and moved;
nothing else depends on it.

The secrets are the Worker's, never in the repository.

**Wording.** The button says "Keep me posted", or "Tell me when it opens" for hosted access once sign-ups exist. It
never says "waitlist". The private beta is copy only: the form asks nothing about it.

### Privacy

The privacy page, `/privacy`, says:

- what is kept: the address and when it was confirmed;
- by whom: Resend and Cloudflare;
- for what: news of fact, and access to the hosted service when it opens;
- for how long;
- how to leave: an unsubscribe link in every mail, and deletion on request;
- that the landing page reads the commit count from GitHub, which sees the visitor's IP address.

It names who runs the list and how to reach them, from the site's data. The live build fails while either is empty. A
person reviews the text before it goes live.

## Sponsor

The sponsor page, `/sponsor`, lists the ways to donate, one card and button each: GitHub Sponsors (monthly or one-time)
and Ko-fi (one-time, no account).

A card shows only once its link is set in the site's data. With none set, the build writes no `/sponsor` page and hides
the Sponsor button and footer link that lead to it.

Nothing else on the site asks for sponsors.

## Docs

One site, one design: the documentation is under `/docs/` on `sofact.dev`, not on a subdomain.

- **REST API reference**: Redoc rendered from the committed `api/openapi.json`.
- **SDK reference**: generated by a script from the docstrings of the public `fact.sdk` names and from the SDK's API
  snapshot (names, signatures, the JSON schemas of `.fact/project.yaml` and schedules), as Markdown pages for Astro
  Starlight. The generator is chosen when it is built.
- **Guides**, for people: written by hand around real workflow files pulled in at build time, so an example cannot
  drift. `fact-check` checks each example.
- **Docs for agents**: plain Markdown under `/docs/agents/`, `/llms.txt`, and one `/llms-full.txt` bundling the
  reference, the authoring rules and the examples.

The docs for agents are part of the product. A person's own coding agent writes a new project's first `.fact/` and fixes
a config that does not read ([onboarding](onboarding.md)), from a prompt fact gives: onboarding's, and every chat's
**With your agent** ([chats](ui-chats.md#in-fact-or-with-your-agent)). They also tell an agent that needs fact's API to
ask its person for an [API token](access.md#api-tokens) in `FACT_API_TOKEN`, and walk them through making one; no prompt
holds a token. Every such prompt links these docs and names the one command that runs `fact-check` ([workflow
versions](workflow-versions.md#checking-a-projects-workflows)).

They are organised by domain, not by use: what fact is and its terms, a project's `.fact/` (its layout, `project.yaml`,
workflows, sandboxes and the check), the SDK reference, the API with its tokens, and planning (specs and tasks). Each
prompt is written for its use and links the pages it needs. Their paths are one list in code, which the prompts link and
the build checks, so a prompt never links a page that does not exist.

Why by domain: one page per prompt would repeat the SDK and the `.fact/` rules in each, and drift apart.

**Each factory serves its own.** The docs for agents ship with fact's code, never from `docs/`, and every factory serves
those of the version it runs: plain Markdown, public, with no sign-in, at `/docs/agents/<version>/` on its own address
(`app.sofact.dev` hosted, `localhost` on a local factory, which the person's agent reaches from the same machine). A
prompt links its factory's address, so the docs always match the SDK the factory runs. No old version is kept: a factory
serves only its own, and the version in the path changes with each deploy.

sofact.dev publishes the newest release's copy, with `/llms.txt` and `/llms-full.txt`, so people and agents find fact.

Why from the factory and not from sofact.dev: a local factory on another commit, or a self-hosted one on an older
release, would send its agent docs for another SDK.

**They are cached.** Since the path names the version, a page never changes: the factory answers it with `Cache-Control:
public, max-age=31536000, immutable`, reading files and no database. Hosted, Cloudflare caches `/docs/agents/*` at the
edge, so a repeat read never reaches the API.

A scheduled task regenerates the reference when the SDK snapshot changes.

## The page rewrites itself

A [scheduled task](scheduled-tasks.md) runs fact on its own site. It rereads the repository, the brand rules and the
image prompts, refreshes the figures and the copy, and opens a pull request with its preview.

It is meant for minor releases. It compares fact's version with the one recorded in the site's data, and ends
`nothing_to_do` when the minor version is the same.

Figures come from the script that reads them; the task never writes one by hand.

It changes only `site/src/content/` and `site/src/data/`, never components, styles or illustrations.

A full regeneration is the goal. Only the figures may merge by themselves, and only once a few have gone through under
review.

## Approved mockups

A design that a person looked at and approved is not described again in a task: the task gets the HTML. How a mockup is
written, approved and deleted is in [Writing issues](../guides/issues.md).

Once a page is built, its mockup is deleted, so it cannot go stale beside the site. The components and `site/DESIGN.md`
are then the reference.

## Still open

- **Features page**: whether it exists, and what is on it.
- **Dark theme** for the site. The pencil images already follow it.
- **Landing variants**: whether a first test is planned, and how it is measured.
