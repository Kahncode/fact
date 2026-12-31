import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import type { IncomingMessage, ServerResponse } from "node:http";
import { fileURLToPath, URL } from "node:url";

import { sentryVitePlugin } from "@sentry/vite-plugin";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import type { ProxyOptions } from "vite";
import { defineConfig } from "vitest/config";

import { HOSTED_MODE, hostedProxy, sameOriginOnly } from "./vite.hosted.ts";

// The dev and preview servers forward API calls, the local sign-in link (`/auth/local`) and the docs for agents, whose
// links are on the UI's address, to the factory API
// (`FACT_API_URL`, the local API by default). They keep the request's host, so the session cookie the sign-in sets is
// the UI's own, sent with every call and stream, and a write's `Origin` is the host the API sees.
// (Vite's string shorthand would rewrite the host, so each entry says `changeOrigin: false`.)
const target = process.env.FACT_API_URL ?? "http://127.0.0.1:8000";
// With FACT_E2E_ROUTE set (`playwright.config.ts`), each request goes to the port its `x-fact-e2e-api-port` header
// names: every Playwright worker runs its own seeded API and sets the header on every request of its browser
// (`e2e/fixtures.ts`), so one server serves them all and the UI stays same-origin.
const E2E_API_PORT = "x-fact-e2e-api-port";

function e2eTarget(req: IncomingMessage): string {
  const port = req.headers[E2E_API_PORT];
  return typeof port === "string" && /^\d{1,5}$/.test(port) ? `http://127.0.0.1:${port}` : target;
}

const forward: ProxyOptions = {
  target,
  changeOrigin: false,
  configure: process.env.FACT_E2E_ROUTE
    ? (proxy) => {
        // Vite calls `proxy.web(req, res, options)` for each request; the target given there wins over the server's
        const web = proxy.web.bind(proxy);
        Object.assign(proxy, {
          web: (req: IncomingMessage, res: ServerResponse, options: object = {}) => {
            web(req, res, { ...options, target: e2eTarget(req) });
          },
        });
      }
    : undefined,
};
const proxy = { "/api": forward, "/auth": forward, "/docs/agents": forward };
// The policy the hosted API sends with the UI (`fact.api.ui.APP_POLICY`): a page an agent shows in a chat cannot send its
// frame to another site. What is proxied keeps the API's own headers.
const headers = { "Content-Security-Policy": "frame-src 'self'" };

// The commit the UI is built (or served by the dev server) from, shown beside the API's when the two differ. An image
// build has no `.git`: docker/api.Dockerfile passes the commit in FACT_FACTORY_SHA.
function uiSha(): string {
  if (process.env.FACT_FACTORY_SHA) return process.env.FACT_FACTORY_SHA;
  try {
    return execFileSync("git", ["rev-parse", "HEAD"], { encoding: "utf8" }).trim();
  } catch {
    return "";
  }
}

// The API's shapes the UI is built for, hashed: what a chat saved on the device was read as (`src/lib/chat-store.ts`).
function apiSchema(): string {
  const schema = readFileSync(fileURLToPath(new URL("./src/api/schema.ts", import.meta.url)));
  return createHash("sha256").update(schema).digest("hex").slice(0, 16);
}

// fact's version, the root pyproject.toml's (docker/api.Dockerfile copies it beside `web/`), else none
function factVersion(): string | undefined {
  try {
    const pyproject = readFileSync(
      fileURLToPath(new URL("../pyproject.toml", import.meta.url)),
      "utf8",
    );
    return /^version = "([^"]+)"$/m.exec(pyproject)?.[1];
  } catch {
    return undefined;
  }
}

// With SENTRY_AUTH_TOKEN (the `api` image's build, `docs/guides/deploy-railway-variables.md`), the build makes hidden
// source maps, uploads them to Sentry's project `fact` for the release the API reports (`fact@<version>+<12-char sha>`,
// as `fact.core.error_reports.release`), each bundle matched to its map by a debug id, and deletes them, so `web/dist`
// serves none (a failed upload only warns). The token's organization auth token names the organization and its region. Without it (dev, tests,
// CI's other jobs) nothing changes: no source maps, no upload.
function sentrySourceMaps() {
  const authToken = process.env.SENTRY_AUTH_TOKEN;
  if (!authToken) return [];
  const version = factVersion();
  const sha = uiSha();
  return sentryVitePlugin({
    authToken,
    project: "fact",
    release: version && sha ? { name: `fact@${version}+${sha.slice(0, 12)}` } : undefined,
    sourcemaps: { delete: true },
    telemetry: false,
    // A failed upload costs readable stack traces, never the deploy
    errorHandler: (error) => {
      console.warn(`Sentry source map upload failed: ${error.message}`);
    },
  });
}

export default defineConfig(({ mode }) => ({
  plugins: [react(), tailwindcss(), sentrySourceMaps(), mode === HOSTED_MODE && sameOriginOnly()],
  define: {
    __FACT_UI_SHA__: JSON.stringify(uiSha()),
    __FACT_API_SCHEMA__: JSON.stringify(apiSchema()),
  },
  resolve: {
    alias: {
      "@": fileURLToPath(new URL("./src", import.meta.url)),
    },
  },
  server: {
    headers,
    proxy: mode === HOSTED_MODE ? hostedProxy() : proxy,
    // the dev server serves no file outside web/ unless named: the rootless Docker steps (src/lib/runner-setup.ts)
    fs: { allow: [".", "../core/src/fact/core/rootless_docker"] },
  },
  preview: { headers, proxy },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["./src/test/setup.ts"],
    // Only to catch a hang: well above the waits' limit (`src/test/setup.ts`), so a wait fails first, with its own message
    testTimeout: 30_000,
    // `expect.poll` has a limit of its own, raised as `findBy`'s is
    expect: { poll: { timeout: 10_000 } },
  },
}));
