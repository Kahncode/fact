import type { Schemas } from "@/api/client";

// fact's docs for agents, which each factory serves for the version it runs (docs/spec/site.md, Docs). A prompt links a
// page only through `agentDocUrl`: `AgentPage` is the API's one list of them (`fact.core.agent_docs`), so naming a page
// that does not exist fails the type-check.

export type AgentPage = Schemas["AgentPage"];

/** The full address of `page`, `docsUrl` being the docs' index as the API gives it (it ends with `/`). */
export function agentDocUrl(docsUrl: string, page: AgentPage): string {
  return new URL(page, docsUrl).toString();
}
