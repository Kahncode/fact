import { spawn, type ChildProcess } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { createInterface } from "node:readline";

import { test as base, expect, type BrowserContextOptions } from "@playwright/test";

import { WEB_URL } from "./web";

// Every scenario starts from the seed. Each Playwright worker runs its own seeded API (`scripts/seeded_api.py`), on a
// free port and a copy of the template `global-setup.ts` seeded, and signs in to it as `fact dev` does; before each
// scenario the API puts itself back to the template (`POST /seeded/reset`: a fresh copy, its stand-ins for Temporal
// started again). The one Vite server forwards each request to the API the header below names (`vite.config.ts`),
// which the worker sets on every request of its browser, `/api/v1/stream` included, so the UI stays same-origin.

export { expect };

const API_PORT_HEADER = "x-fact-e2e-api-port";
const READY = /^seeded API listening on (http:\/\/\S+)$/;
const START_TIMEOUT = 60_000;
const STOP_TIMEOUT = 10_000;

export type Role = "viewer" | "member" | "admin";
type StorageState = Exclude<BrowserContextOptions["storageState"], string | undefined>;

export interface SeededApi {
  /** The API's own URL, for calls that skip the UI. */
  url: string;
  /** The header that sends a request through the Vite server to this API. */
  route: Record<string, string>;
  /** `route` and the local provider's token: a `service` credential, as the workers send it. */
  service: Record<string, string>;
  /** The session cookies of the private project `vault`'s viewer, member and admin (`scripts/seeded_roles.py`). */
  roles: Record<Role, string>;
  /** The signed-in session every scenario starts with. */
  session: StorageState;
}

/** Starts the seeded API on a free port and resolves with its URL once it answers. */
function start(folder: string): Promise<{ child: ChildProcess; url: string }> {
  const template = process.env.FACT_E2E_TEMPLATE;
  if (!template)
    throw new Error("FACT_E2E_TEMPLATE is not set: run through `playwright.config.ts`");
  const args = ["run", "python", "../scripts/seeded_api.py", "--port", "0", "--template", template];
  args.push(
    "--token-file",
    path.join(folder, "token"),
    "--roles-file",
    path.join(folder, "roles.json"),
  );
  // closing its stdin stops it, also when this worker dies without its teardown
  const child = spawn("uv", [...args, "--stop-on-stdin-close"], {
    stdio: ["pipe", "pipe", "inherit"],
  });
  const output: string[] = []; // its last lines, shown if it ends before it answers
  return new Promise((resolve, reject) => {
    const fail = (why: string) => {
      clearTimeout(timer);
      child.kill();
      reject(new Error(`the seeded API ${why}:\n${output.join("\n")}`));
    };
    const timer = setTimeout(() => {
      fail(`did not answer within ${String(START_TIMEOUT)} ms`);
    }, START_TIMEOUT);
    child.once("exit", (code) => {
      fail(`exited (${String(code)}) before it answered`);
    });
    // read every line, so its log never fills the pipe
    createInterface({ input: child.stdout }).on("line", (line) => {
      const ready = READY.exec(line);
      if (ready) {
        clearTimeout(timer);
        child.removeAllListeners("exit");
        resolve({ child, url: ready[1] ?? "" });
      }
      output.push(line);
      if (output.length > 40) output.shift();
    });
  });
}

/** Stops the seeded API through its stdin, which lets it remove its data folder; kills it if it does not stop. */
async function stop(child: ChildProcess) {
  if (child.exitCode !== null) return;
  const exited = new Promise((resolve) => child.once("exit", resolve));
  child.stdin?.end();
  const timer = setTimeout(() => child.kill(), STOP_TIMEOUT);
  await exited;
  clearTimeout(timer);
}

// (a fixture's callback is named `provide`, not `use`: the React hooks rule would read `use` as a hook)
export const test = base.extend<{ resetSeededApi: undefined }, { seededApi: SeededApi }>({
  seededApi: [
    async ({ browser }, provide) => {
      const folder = mkdtempSync(path.join(tmpdir(), "fact-e2e-worker-"));
      const { child, url } = await start(folder);
      try {
        const route = { [API_PORT_HEADER]: new URL(url).port };
        const token = readFileSync(path.join(folder, "token"), "utf-8").trim();
        const service = { ...route, Authorization: `Bearer ${token}` };
        const roles = JSON.parse(readFileSync(path.join(folder, "roles.json"), "utf-8")) as Record<
          Role,
          string
        >;

        // Sign in as `fact dev` does: ask the API for a one-time code, open its sign-in link, keep the session cookie.
        const issued = await fetch(`${url}/api/v1/auth/local/codes`, {
          method: "POST",
          headers: service,
        });
        expect(issued.ok).toBe(true);
        const { path: link } = (await issued.json()) as { path: string };
        const context = await browser.newContext({ baseURL: WEB_URL, extraHTTPHeaders: route });
        const page = await context.newPage();
        await page.goto(link);
        // Home: its inbox opens its first item, `?item=<id>`
        await expect(page).toHaveURL(/\/(\?item=\d+)?$/);
        const session = await context.storageState();
        await context.close();

        await provide({ url, route, service, roles, session });
      } finally {
        await stop(child);
        rmSync(folder, { recursive: true, force: true });
      }
    },
    { scope: "worker", timeout: START_TIMEOUT + 30_000 },
  ],
  // an automatic fixture is set up before the others: the context opens on the seed
  resetSeededApi: [
    async ({ seededApi }, provide) => {
      const reset = await fetch(`${seededApi.url}/seeded/reset`, { method: "POST" });
      expect(reset.status, await reset.text()).toBe(204);
      await provide(undefined);
    },
    { auto: true },
  ],
  extraHTTPHeaders: async ({ seededApi }, provide) => {
    await provide(seededApi.route);
  },
  storageState: async ({ seededApi }, provide) => {
    await provide(seededApi.session);
  },
});

/** The session cookie of `vault`'s `role`, for `context.addCookies`. */
export function roleCookie(api: SeededApi, role: Role) {
  return {
    name: "fact_session",
    value: api.roles[role],
    url: WEB_URL,
    httpOnly: true,
    sameSite: "Strict" as const,
  };
}
