# site

The public website, `sofact.dev` (`docs/spec/20-site.md`): Astro (static output), Tailwind, pnpm. Not the app (`web/`).

## Run it locally

Node.js 22.23.4 or later and pnpm (`corepack enable` installs the version `package.json` pins), and uv for the scripts run from the repository root. The pencil masks are in git LFS; a checkout without LFS works too, as `pnpm build` fills their pointers first (Images, below). In `site/`:

| Task                                                                                                   | Command                                                              |
| ------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------- |
| Install                                                                                                | `pnpm install --frozen-lockfile`                                     |
| Dev server (`http://localhost:4321`)                                                                   | `pnpm dev`                                                           |
| Lint: ESLint (typescript-eslint strict) and Prettier                                                   | `pnpm lint` (`pnpm format` to fix formatting)                        |
| Type-check (`astro check`)                                                                             | `pnpm typecheck`                                                     |
| Build into `dist/`                                                                                     | `pnpm build` (`pnpm preview` serves it)                              |
| The live build: fails while `controller_name` or `privacy_contact` in `src/data/links.yaml` is empty   | `SITE_ENV=production pnpm build`                                     |
| The signup's tests (Vitest; no network)                                                                | `pnpm test`                                                          |
| The built site with the signup Functions on `http://localhost:8788` (below)                            | `pnpm preview:functions`                                             |
| Refresh the figures `src/data/facts.json` (from the repository root)                                   | `uv run python scripts/site_facts.py`                                |
| Make the masks of the logomark and the illustrations after a source changed (from the repository root) | `uv run scripts/pencil_masks.py` (the pre-commit hook runs it)       |
| Regenerate the tokens after `web/design/tokens.json` changed (from the repository root)                | `uv run python scripts/site_tokens.py` (`--check` fails while stale) |

CI's `site` job runs lint, typecheck, the tests, the token check and the build on a change under `site/`, to `web/design/tokens.json`, to `scripts/site_tokens.py`, `scripts/design_system.py` or `scripts/site_facts.py`. It checks out with LFS, so the build's prebuild downloads nothing.

## Where things live

- **Copy:** Markdown or MDX in `src/content/` (the `copy` collection, `src/content.config.ts`). A rewrite of the copy touches these files only, never components or styles. The words follow `docs/brand/voice.md`. The landing page is one file per section in `src/content/landing/` (frontmatter for the eyebrow, title, calls to action, notes and figure labels; Markdown for the body), plus `header.md` (the page's title and description) and `footer.md`; each section's component checks its frontmatter (`src/lib/copy.ts`). `scripts/tests/test_site_copy.py` holds "software factory" to the hero's tagline and the founder to the footer.
- **Data:** small facts in `src/data/`, YAML or JSON (the `data` collection): figures and the fact version, written by the script that reads them, never typed. `links.yaml` is every link the page has (GitHub, Discord, docs, privacy, `sponsor`; `controller_name` and `privacy_contact` for the privacy page; `github_sponsors` and `kofi`, the donation pages, set by a person); an empty link shows its button disabled, except the donation links: while both are empty the `/sponsor` page is not built and the Sponsor button and footer link are hidden (`sponsoring` in `src/lib/copy.ts`). `facts.json`, written by `scripts/site_facts.py`, holds the figures read from the repository (`fact_version`, `as_of`, `first_commit`, `days_since_first_commit`, `commits_on_main`, and `merged_pull_requests` when the script ran with `GITHUB_TOKEN`); its shape is the `facts` collection in `src/content.config.ts` and `src/data/facts.schema.json`, with room for the public instance's `cost_per_pr_usd`, `token_spend_usd` and `tokens`. A figure that could not be read is absent, never 0; the proof section shows the keys `proof.md` names that the file has.
- **Samples:** `src/samples/landing.yaml`, the numbers of the page's sample widgets (the wall of runs, the graphs, the day, the cost trend), so no component or copy file types one.
- **Images:** each generated pencil image (the logomark, the illustrations) is two masks in `src/assets/pencil/`, `<name>-line.webp` and `<name>-accent.webp`, committed in git LFS and drawn by `PencilImage` in the tokens' `ink` and `sage`. Their sources are outside `site/`, in one folder `brand/pencil/` (`<name>.png` or `.jpg`, shared with the app, whose masks of the same images are in `web/public/brand/pencil/`), never shipped; `scripts/pencil_masks.py` makes the masks before the commit (the pre-commit hook, CI's `--check`). Before `astro build`, the `prebuild` script `scripts/lfs-fetch.ts` (Node alone, no Python) replaces each LFS pointer under `src/assets/pencil/` with its object from GitHub's LFS batch API, checked against the pointer's size and SHA-256, as `deploy/api/lfs_fetch.py` does for the api image; a file that is not a pointer is left alone, and any error fails the build.
- **Pages:** `src/pages/` (`/`, `/privacy` from `src/content/legal/privacy.md`, `/sponsor` from `src/content/sponsor.md` (`src/pages/[sponsor].astro`, built only once a donation link is set), `/subscribe/<state>` the signup's answers to a refused link from `src/content/subscribe/`); the base layout (paper, grain, fonts) is `src/layouts/Base.astro`.
- **Styles:** `src/styles/global.css`; the tokens are `src/styles/tokens.css`, generated. The look and the site-only components are in `DESIGN.md`.
- **Functions:** Cloudflare Pages Functions in `functions/` (the signup, under `/api/`), thin entries over `src/signup/` (below).

## The signup

"Keep me posted" (`docs/spec/20-site.md`, Signup): double opt-in, no database.

- `POST /api/subscribe` (`functions/api/subscribe.ts`): checks the address, signs a token (HMAC-SHA-256 of the address and an expiry 48 hours on, `src/signup/token.ts`) and mails one confirmation link `/api/confirm?token=...` through Resend from `no-reply@sofact.dev`. It answers JSON to the page's form and a redirect to `/?subscribe=<sent|invalid|failed>#community` to a plain post. A filled honeypot (`website`) is answered as sent and mails nothing; the same address twice within an hour gets one mail (a mark in the Cache API, set before the send and cleared if it fails; it is kept per Cloudflare location and does nothing on `*.pages.dev` preview hosts, so it is a brake on repeats, not a guarantee).
- `GET /api/confirm` (`functions/api/confirm.ts`): verifies the signature and the expiry, adds the address as a contact of the audience and redirects to `/?subscribe=confirmed#community`. An address that left the list (a contact Resend keeps as unsubscribed) is put back on it. A changed, expired or used link (the address already subscribed in the audience) gets its page from `/subscribe/<state>` with a 4xx.
- The logic is `src/signup/signup.ts`, with the mail, the list, the clock and the pages injected; the Resend calls are `src/signup/resend.ts` (its `fetch` injected), so `pnpm test` needs no network.

**Pages environment variables** (set by a person in the Pages project, never in the repository): `SUBSCRIBE_SECRET` (the signing key, a long random string; changing it voids the links in flight), `RESEND_API_KEY` (a key that can send and manage contacts), `RESEND_AUDIENCE_ID` (the audience the contacts go to). Without them the Functions refuse to run and the form says it failed.

**Locally, no accounts**: `pnpm preview:functions` builds the site and serves `dist/` with the two Functions on `http://localhost:8788` (`dev/preview-functions.ts`, a Node server running the same code, as the Workers runtime cannot write a local file). It reads `site/.dev.vars` (git-ignored, the format `wrangler pages dev` reads). With no `RESEND_API_KEY` there, a signup prints its confirmation link in the terminal instead of mailing it, and opening the link adds the address to `site/.dev-contacts.json` (git-ignored). Without `SUBSCRIBE_SECRET` the server makes one for the run, so links die when it stops. To try Resend for real, put the three variables in `.dev.vars`.

## Hosting

Cloudflare Pages (`wrangler.jsonc`): the static build in `dist/`, Functions from `functions/`. A person connects the Pages project; CI only checks and builds. Pages checks out without LFS: its `pnpm build` fetches the pencil masks itself (Images, above), from the public repository with no credentials.
