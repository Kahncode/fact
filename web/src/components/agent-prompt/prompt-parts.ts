import type { Schemas } from "@/api/client";
import { agentDocUrl, type AgentPage } from "@/lib/agent-docs";

// What the prompts for the person's own agent share (`chat-prompts.ts`): what they are written from, what fact is, the
// docs to read, and how the API is called.

/** What every prompt is written from: the project, and this factory's version, docs and check. */
export interface PromptFacts {
  project: Schemas["ProjectDetail"];
  version: Pick<Schemas["VersionOut"], "fact_version" | "agents">;
  /** The chat's task, or its gate's run's. */
  task?: Pick<Schemas["TaskDetail"], "key" | "title" | "body" | "acceptance_criteria"> | undefined;
  /** The gate's run. */
  run?: Pick<Schemas["RunDetail"], "task_key" | "prs"> | undefined;
}

/** The factory's own address, which its docs are on. */
export function factoryUrl(facts: PromptFacts): string {
  return new URL(facts.version.agents.docs_url).origin;
}

export function page(facts: PromptFacts, name: AgentPage): string {
  return agentDocUrl(facts.version.agents.docs_url, name);
}

export function docs(facts: PromptFacts, pages: [AgentPage, string][]): string {
  const lines = pages.map(([name, use]) => `- ${use}: ${page(facts, name)}`);
  return `Read these pages of fact's docs for agents first, at the version this factory runs (fact ${facts.version.fact_version}):\n\n${lines.join("\n")}`;
}

export function opening(facts: PromptFacts, job: string): string {
  const { name, home_repo } = facts.project;
  return `You are in my checkout of \`${home_repo}\`, the home repository of the project \`${name}\` on fact (${factoryUrl(facts)}/projects/${encodeURIComponent(name)}). fact is a software factory: it turns a project's tasks into reviewed pull requests. ${job}`;
}

/** How to call the API as the person: never a token here, the docs say how the person makes one. */
export function calling(facts: PromptFacts, right: "Read" | "Read and write"): string {
  return `Call fact's API as me, with the API token in the environment variable \`FACT_API_TOKEN\`. Never print it. If it is not set, ask me to make one with the right **${right}** and walk me through it, as ${page(facts, "api.md")} says.`;
}
