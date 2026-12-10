# One seeded API per Playwright worker, reset in place before each scenario

**What:** #806. `web/e2e/global-setup.ts` seeds one template per run (`scripts/seeded_api.py --write-template`: the data folder, `demo`'s home checkout, the roles' cookies). The worker-scoped fixture `seededApi` (`web/e2e/fixtures.ts`) starts `seeded_api.py --port 0 --template <dir> --stop-on-stdin-close`, reads the port from its `seeded API listening on <url>` line, signs in to it with a one-time code and keeps the token, session and `vault` cookies in memory. The automatic test-scoped fixture `resetSeededApi` calls `POST /seeded/reset` before every scenario. The UI is built into `web/e2e/.dist/` and served by one `vite preview` with `FACT_E2E_ROUTE` set, whose proxy sends each `/api` and `/auth` request to the port in its `x-fact-e2e-api-port` header (`web/vite.config.ts`), set by each worker through `extraHTTPHeaders`. `playwright.config.ts` has one `chromium` project, no `reuseExistingServer`, and `workers: availableParallelism()`.

**Why:** scenarios shared one seeded API and were ordered by chained projects, so they depended on each other (the testing skill's Independent).

**Choices:**
- Reset in place, not a process restart: `SeededServer` (the ASGI app `seeded_api.py` serves) waits up to 10 s for running requests (streams excepted), stops the stand-ins (`seeded_onboarding.stop`, `seeded_planning.stop`) and the API, then starts a new API on a fresh copy in a new data folder (`data-<n>`), so no file an old connection holds is replaced. The socket stays bound, so the port and the browser's session stay valid (the copy keeps the local token that signs the cookies). A restart would need a new port, or a wait on the old one, and a new sign-in each time.
- `vite preview` of a build instead of the dev server: the dev server serves every module to each new browser context, which held the workers to the pace of one.
- `workers: availableParallelism()` instead of Playwright's default (half of `os.cpus()`), which counts the host's cores in a container limited to fewer.
- A worker's API stops when its stdin closes, so it goes even when the worker dies without its teardown.
