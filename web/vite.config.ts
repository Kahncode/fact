import { execFileSync } from "node:child_process";
import type { IncomingMessage, ServerResponse } from "node:http";
import { fileURLToPath, URL } from "node:url";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import type { ProxyOptions } from "vite";
import { defineConfig } from "vitest/config";

// The dev and preview servers forward API calls, and the local sign-in link (`/auth/local`), to the factory API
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
const proxy = { "/api": forward, "/auth": forward };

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

export default defineConfig({
  plugins: [react(), tailwindcss()],
  define: { __FACT_UI_SHA__: JSON.stringify(uiSha()) },
  resolve: {
    alias: {
      "@": fileURLToPath(new URL("./src", import.meta.url)),
    },
  },
  server: { proxy },
  preview: { proxy },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["./src/test/setup.ts"],
  },
});
