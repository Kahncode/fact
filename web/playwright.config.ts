import { availableParallelism } from "node:os";

import { defineConfig, devices } from "@playwright/test";

import { WEB_PORT, WEB_URL } from "./e2e/web";

// End-to-end scenarios run the UI against a real API on a temporary database seeded with sample runs
// (`scripts/seeded_api.py`). Each worker runs its own, signed in to it as `fact dev` signs in, and puts it back to the
// seed before every scenario (`e2e/fixtures.ts`): a scenario never sees another's writes, so they run in any order and
// at any worker count. `e2e/global-setup.ts` seeds the template they copy.
//
// The UI is built (about a second) and served by one `vite preview`, which forwards `/api` and `/auth` to the API each
// request names (FACT_E2E_ROUTE, `vite.config.ts`): the dev server, serving every module to each new browser context,
// held the workers back to the pace of one. It is always started here, never reused, so a local run is the run CI
// makes.
const dist = "e2e/.dist";
const build = `pnpm exec vite build --outDir ${dist} --emptyOutDir`;
const preview = `pnpm exec vite preview --outDir ${dist} --host 127.0.0.1 --port ${String(WEB_PORT)} --strictPort`;

export default defineConfig({
  testDir: "./e2e",
  globalSetup: "./e2e/global-setup.ts",
  forbidOnly: Boolean(process.env.CI),
  // One per CPU the process may use: Playwright's default, half of `os.cpus()`, counts the host's cores in a container
  // limited to fewer, and a worker is a browser, an API and their share of the preview server.
  workers: availableParallelism(),
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  // Only to catch a hang, as in `vite.config.ts`: a page's first load right after a reset takes 4 to 5 s when every
  // worker loads one at once, so the default 5 s measured the machine's load. A wait fails before its test does.
  expect: { timeout: 15_000 },
  timeout: 60_000,
  use: { ...devices["Desktop Chrome"], baseURL: WEB_URL, trace: "retain-on-failure" },
  projects: [{ name: "chromium" }],
  webServer: {
    command: `${build} && ${preview}`,
    url: WEB_URL,
    env: { FACT_E2E_ROUTE: "1" },
  },
});
