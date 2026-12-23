// The docs for agents under /docs/agents/ (docs/spec/site.md, Docs): plain Markdown, served by the Worker so
// `/docs/agents/` answers its `index.md` and every page says it is Markdown. The files are the static build's
// (src/pages/docs/agents/).
import type { Env } from "./signup/cloudflare.ts";

export const AGENT_DOCS = "/docs/agents";

const MARKDOWN = "text/markdown; charset=utf-8";

/** Whether the Worker answers `pathname` as a doc for agents: `/docs/agents` and everything under it. */
export function isAgentDoc(pathname: string): boolean {
  return pathname === AGENT_DOCS || pathname.startsWith(`${AGENT_DOCS}/`);
}

/** Answer a doc for agents from the static build, as Markdown; a missing one keeps its 404. */
export async function agentDoc(request: Request, assets: Env["ASSETS"]): Promise<Response> {
  const { pathname } = new URL(request.url);
  const folder = pathname.replace(/\/$/, "") === AGENT_DOCS;
  const file = folder ? `${AGENT_DOCS}/index.md` : pathname;
  const found = await assets.fetch(new URL(file, request.url).toString());
  if (!found.ok) return found;
  const headers = new Headers(found.headers);
  headers.set("Content-Type", MARKDOWN);
  return new Response(found.body, { status: found.status, headers });
}
