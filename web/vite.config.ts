import { execFileSync } from "node:child_process";
import { fileURLToPath, URL } from "node:url";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The dev and preview servers forward API calls, and the local sign-in link (`/auth/local`), to the factory API
// (`FACT_API_URL`, the local API by default). They keep the request's host, so the session cookie the sign-in sets is
// the UI's own, sent with every call and stream, and a write's `Origin` is the host the API sees.
// (Vite's string shorthand would rewrite the host, so each entry says `changeOrigin: false`.)
const forward = {
  target: process.env.FACT_API_URL ?? "http://127.0.0.1:8000",
  changeOrigin: false,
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
