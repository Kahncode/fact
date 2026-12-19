import { fileURLToPath, URL } from "node:url";

import type { Plugin, ProxyOptions } from "vite";
import { loadEnv } from "vite";

// `pnpm dev:hosted` (Vite's mode `hosted`): the dev server of this checkout's UI, on the hosted factory's data.
// It sends the person's own API token with every call, so nobody signs in here and the browser never holds the token.
// What a call may do is the token's to say: the API refuses every write of a Read token.

export const HOSTED_MODE = "hosted"; // `src/lib/telemetry.ts` knows it too: the UI then reports nothing
const HOSTED_URL = "https://app.sofact.dev";
const TOKEN = "FACT_API_TOKEN";
const ROOT = fileURLToPath(new URL("..", import.meta.url)); // the checkout, whose `.env` holds its secrets

function apiToken(): string {
  const token = loadEnv(HOSTED_MODE, ROOT, TOKEN)[TOKEN]; // the environment's wins over `.env`'s
  if (token) return token;
  throw new Error(
    `${TOKEN} is not set: create an API token on ${HOSTED_URL}/account/api-tokens and put it in ${ROOT}.env`,
  );
}

/** Forward the API calls to the hosted factory under its own host, as the token's person. */
export function hostedProxy(): Record<string, ProxyOptions> {
  return {
    "/api": {
      target: HOSTED_URL,
      changeOrigin: true, // Cloudflare answers only for the host it serves
      headers: { authorization: `Bearer ${apiToken()}` },
      configure: (proxy) => {
        // Cookies are shared by every port of a host: `fact dev`'s session stays here, and a logout here keeps it
        proxy.on("proxyReq", (request) => {
          request.removeHeader("cookie");
        });
        proxy.on("proxyRes", (response) => {
          delete response.headers["set-cookie"];
        });
      },
    },
  };
}

/**
 * Refuse an API call another site's page makes: the proxy would send it with the token, so any page open in the browser
 * could act as its person. The browser names where a call comes from in `Sec-Fetch-Site`.
 */
export function sameOriginOnly(): Plugin {
  return {
    name: "fact-hosted-same-origin",
    configureServer(server) {
      server.middlewares.use("/api", (request, response, next) => {
        const site = request.headers["sec-fetch-site"];
        if (site === undefined || site === "same-origin" || site === "none") {
          next();
          return;
        }
        response.statusCode = 403;
        response.end("a call from another origin");
      });
    },
  };
}
