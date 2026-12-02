# site

The public website, `sofact.dev` (`docs/spec/20-site.md`): Astro (static output), Tailwind, pnpm. Not the app (`web/`).

## Run it locally

Node.js 22.23.4 or later and pnpm (`corepack enable` installs the version `package.json` pins). In `site/`:

| Task                                                                                         | Command                                                              |
| -------------------------------------------------------------------------------------------- | -------------------------------------------------------------------- |
| Install                                                                                      | `pnpm install --frozen-lockfile`                                     |
| Dev server (`http://localhost:4321`)                                                         | `pnpm dev`                                                           |
| Lint: ESLint (typescript-eslint strict) and Prettier                                         | `pnpm lint` (`pnpm format` to fix formatting)                        |
| Type-check (`astro check`)                                                                   | `pnpm typecheck`                                                     |
| Build into `dist/`                                                                           | `pnpm build` (`pnpm preview` serves it)                              |
| Regenerate the tokens after `docs/web/design/tokens.json` changed (from the repository root) | `uv run python scripts/site_tokens.py` (`--check` fails while stale) |

CI's `site` job runs lint, typecheck, the token check and the build on a change under `site/`, to `docs/web/design/tokens.json` or to `scripts/site_tokens.py`.

## Where things live

- **Copy:** Markdown or MDX in `src/content/` (the `copy` collection, `src/content.config.ts`). A rewrite of the copy touches these files only, never components or styles. The words follow `docs/brand/voice.md`.
- **Data:** small facts in `src/data/`, YAML or JSON (the `data` collection): figures and the fact version, written by the script that reads them, never typed.
- **Pages:** `src/pages/`; the base layout (paper, grain, fonts) is `src/layouts/Base.astro`.
- **Styles:** `src/styles/global.css`; the tokens are `src/styles/tokens.css`, generated. The look and the site-only components are in `DESIGN.md`.
- **Functions:** Cloudflare Pages Functions in `functions/` (the signup, under `/api/`).

## Hosting

Cloudflare Pages (`wrangler.jsonc`): the static build in `dist/`, Functions from `functions/`. A person connects the Pages project; CI only checks and builds.
