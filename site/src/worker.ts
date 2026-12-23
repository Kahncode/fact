// The site's Worker (wrangler.jsonc): the signup under /api/ (src/signup/signup.ts), every other path the static
// build in dist/. `POST /api/subscribe` is the "Keep me posted" form; `GET /api/confirm?token=...` the link in its mail.
// The docs for agents under /docs/agents/ are the static build's too, answered as Markdown (src/agent-docs.ts).
import { agentDoc, isAgentDoc } from "./agent-docs.ts";
import { assetPage, cloudflareDeps, notConfigured, type Env } from "./signup/cloudflare.ts";
import { confirm, subscribe } from "./signup/signup.ts";

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const { pathname } = new URL(request.url);
    if (pathname === "/api/subscribe" && request.method === "POST") {
      const deps = cloudflareDeps(env);
      return deps ? subscribe(request, deps) : notConfigured(request);
    }
    if (pathname === "/api/confirm" && request.method === "GET") {
      const deps = cloudflareDeps(env);
      return deps ? confirm(request, deps) : assetPage(env.ASSETS)("failed", 503, request);
    }
    if (pathname.startsWith("/api/")) return new Response("Not found", { status: 404 });
    if (isAgentDoc(pathname)) return agentDoc(request, env.ASSETS);
    return env.ASSETS.fetch(request);
  },
};
