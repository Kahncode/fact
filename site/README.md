# site

The public website, `sofact.dev` (`docs/spec/20-site.md`): Astro (static output), Tailwind, pnpm. Not the app (`web/`).

## Run it locally

Node.js 22.23.4 or later and pnpm (`corepack enable` installs the version `package.json` pins), uv (for `scripts/site_paper.py`) and the git LFS files (the logomark). In `site/`:

| Task                                                                                         | Command                                                              |
| -------------------------------------------------------------------------------------------- | -------------------------------------------------------------------- |
| Install                                                                                      | `pnpm install --frozen-lockfile`                                     |
| Dev server (`http://localhost:4321`)                                                         | `pnpm dev`                                                           |
| Lint: ESLint (typescript-eslint strict) and Prettier                                         | `pnpm lint` (`pnpm format` to fix formatting)                        |
| Type-check (`astro check`)                                                                   | `pnpm typecheck`                                                     |
| Build into `dist/`                                                                           | `pnpm build` (`pnpm preview` serves it)                              |
| Make the logomark and the illustrations blend into the paper (`dev` and `build` run it)      | `pnpm paper` (`uv run ../scripts/site_paper.py`)                     |
| Regenerate the tokens after `docs/web/design/tokens.json` changed (from the repository root) | `uv run python scripts/site_tokens.py` (`--check` fails while stale) |

CI's `site` job runs lint, typecheck, the token check and the build on a change under `site/`, to `docs/web/design/tokens.json`, to `scripts/site_tokens.py`, to `scripts/site_paper.py` or to the logomark.

## Where things live

- **Copy:** Markdown or MDX in `src/content/` (the `copy` collection, `src/content.config.ts`). A rewrite of the copy touches these files only, never components or styles. The words follow `docs/brand/voice.md`. The landing page is one file per section in `src/content/landing/` (frontmatter for the eyebrow, title, calls to action, notes and figure labels; Markdown for the body), plus `header.md` and `footer.md`; each section's component checks its frontmatter (`src/lib/copy.ts`). `scripts/tests/test_site_copy.py` holds "software factory" to the hero's tagline and the founder to the footer.
- **Data:** small facts in `src/data/`, YAML or JSON (the `data` collection): figures and the fact version, written by the script that reads them, never typed. `links.yaml` is every link the page has (GitHub, Discord, docs, privacy; `controller_name` and `privacy_contact` for the privacy page); an empty link shows its button disabled. `facts.json`, written by the figures script, holds the proof section's figures under the keys `proof.md` names (`days_since_first_commit`, `commits_by_fact`, `token_spend_usd`); a figure shows only when the file has it.
- **Samples:** `src/samples/landing.yaml`, the numbers of the page's sample widgets (the wall of runs, the graphs, the day, the real run), so no component or copy file types one.
- **Images:** the logomark comes from `web/public/brand/logomark.png`; illustrations are committed as `src/assets/illustrations/<name>.png`. `scripts/site_paper.py` writes their `.webp` (git-ignored) with the cream background made white.
- **Pages:** `src/pages/`; the base layout (paper, grain, fonts) is `src/layouts/Base.astro`.
- **Styles:** `src/styles/global.css`; the tokens are `src/styles/tokens.css`, generated. The look and the site-only components are in `DESIGN.md`.
- **Functions:** Cloudflare Pages Functions in `functions/` (the signup, under `/api/`).

## Hosting

Cloudflare Pages (`wrangler.jsonc`): the static build in `dist/`, Functions from `functions/`. A person connects the Pages project; CI only checks and builds.
