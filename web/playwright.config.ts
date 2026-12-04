import { defineConfig, devices } from "@playwright/test";

import { ROLES_FILE, STORAGE_STATE, TOKEN_FILE } from "./e2e/auth";

// End-to-end scenarios run the UI against a real API on a temporary database seeded with sample runs
// (`scripts/seeded_api.py`); the Vite dev server proxies `/api` and `/auth` to it. The `sign-in` project signs in through
// the one-time link, as `fact dev` opens it, and every scenario starts with its session cookie.
const apiPort = 8765;
const webPort = 5174;
const apiUrl = `http://127.0.0.1:${String(apiPort)}`;
const webUrl = `http://127.0.0.1:${String(webPort)}`;
const reuseExistingServer = !process.env.CI;

export default defineConfig({
  testDir: "./e2e",
  forbidOnly: Boolean(process.env.CI),
  // Every scenario shares one seeded API (one process on SQLite): past a few workers requests only queue, and on a
  // many-core machine (half its cores by default) an action such as answering a gate outlasts `expect`'s 5 s.
  workers: 4,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: { baseURL: webUrl, trace: "retain-on-failure" },
  // `tasks.spec.ts` and `new-project.spec.ts` start runs, which the runs lists and Home would show, so they run once the
  // others are done; `plan.spec.ts` adds a session task to `demo`'s tasks, which `tasks.spec.ts` counts, so it runs last.
  projects: [
    { name: "sign-in", use: { ...devices["Desktop Chrome"] }, testMatch: /\.setup\.ts/ },
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"], storageState: STORAGE_STATE },
      testIgnore: /(tasks|new-project|plan)\.spec\.ts/,
      dependencies: ["sign-in"],
    },
    {
      name: "chromium-starts-runs",
      use: { ...devices["Desktop Chrome"], storageState: STORAGE_STATE },
      testMatch: /(tasks|new-project)\.spec\.ts/,
      dependencies: ["chromium"],
    },
    {
      name: "chromium-plans",
      use: { ...devices["Desktop Chrome"], storageState: STORAGE_STATE },
      testMatch: /plan\.spec\.ts/,
      dependencies: ["chromium-starts-runs"],
    },
  ],
  webServer: [
    {
      command: `uv run python ../scripts/seeded_api.py --port ${String(apiPort)} --token-file ${TOKEN_FILE} --roles-file ${ROLES_FILE}`,
      url: `${apiUrl}/health`,
      reuseExistingServer,
      // SIGTERM lets uvicorn stop, so the script removes its temporary database (the default is SIGKILL).
      gracefulShutdown: { signal: "SIGTERM", timeout: 10_000 },
      timeout: 120_000,
    },
    {
      command: `pnpm exec vite --host 127.0.0.1 --port ${String(webPort)} --strictPort`,
      url: webUrl,
      env: { FACT_API_URL: apiUrl },
      reuseExistingServer,
    },
  ],
});
