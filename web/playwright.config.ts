import { defineConfig, devices } from "@playwright/test";

// End-to-end scenarios run the UI against a real API on a temporary database seeded with sample runs
// (`scripts/seeded_api.py`); the Vite dev server proxies `/api` to it.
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
  // `tasks.spec.ts` starts a run, which the runs lists and Home would show, so it runs once the others are done.
  projects: [
    { name: "chromium", use: { ...devices["Desktop Chrome"] }, testIgnore: /tasks\.spec\.ts/ },
    {
      name: "chromium-starts-runs",
      use: { ...devices["Desktop Chrome"] },
      testMatch: /tasks\.spec\.ts/,
      dependencies: ["chromium"],
    },
  ],
  webServer: [
    {
      command: `uv run python ../scripts/seeded_api.py --port ${String(apiPort)}`,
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
