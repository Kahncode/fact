// The docs for agents under /docs/agents/ (docs/spec/site.md, Docs): plain Markdown, served by the Worker so a folder
// (`/docs/agents/`, `/docs/agents/<version>/`) answers its `index.md` and every page says it is Markdown. The files
// are the static build's (src/pages/docs/agents/).
import type { Env } from "./signup/cloudflare.ts";

export const AGENT_DOCS = "/docs/agents";

const TYPES: Record<string, string> = {
  md: "text/markdown; charset=utf-8",
  txt: "text/plain; charset=utf-8",
};

/** Whether the Worker answers `pathname` as a doc for agents: `/docs/agents` and everything under it. */
export function isAgentDoc(pathname: string): boolean {
  return pathname === AGENT_DOCS || pathname.startsWith(`${AGENT_DOCS}/`);
}

/**
 * The file of the static build a path names: a path not ending in `.md` or `.txt` is a folder, which is its
 * `index.md` (a version folder holds dots too: `/docs/agents/0.27.8`).
 */
export function agentDocFile(pathname: string): string {
  return /\.(md|txt)$/.test(pathname) ? pathname : `${pathname.replace(/\/$/, "")}/index.md`;
}

/** Answer a doc for agents from the static build, with its Markdown or text type; a missing one keeps its 404. */
export async function agentDoc(request: Request, assets: Env["ASSETS"]): Promise<Response> {
  const file = agentDocFile(new URL(request.url).pathname);
  const found = await assets.fetch(new URL(file, request.url).toString());
  const extension = file.slice(file.lastIndexOf(".") + 1);
  const type = found.ok ? TYPES[extension] : undefined;
  if (type === undefined) return found;
  const headers = new Headers(found.headers);
  headers.set("Content-Type", type);
  return new Response(found.body, { status: found.status, headers });
}
