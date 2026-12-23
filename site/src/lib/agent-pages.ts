// The docs for agents (docs/spec/site.md, Docs): fact's own pages, read at build from where its code ships them
// (`fact.core.agent_docs`, written by scripts/agent_docs.py), so the site publishes those of the version on `main` and
// keeps no other. A factory serves its own copy, which its prompts link. The index is the list: `llms.txt` is it, and
// `llms-full.txt` every page in its order.

import { AGENT_DOCS } from "../agent-docs.ts";

const files = import.meta.glob<string>("../../../core/src/fact/core/agent_docs_pages/*.md", {
  query: "?raw",
  import: "default",
  eager: true,
});

export const INDEX = "index.md";

const LINK = /\]\(([\w-]+\.md)\)/g; // a page's link to another, relative to it

/** Every page by its file name, `index.md` included. */
export function pages(): Map<string, string> {
  const found = new Map(
    Object.entries(files).map(([path, text]) => [path.slice(path.lastIndexOf("/") + 1), text]),
  );
  if (!found.has(INDEX))
    throw new Error(
      "No docs for agents in core/src/fact/core/agent_docs_pages/: run scripts/agent_docs.py",
    );
  return found;
}

function page(all: Map<string, string>, name: string): string {
  const text = all.get(name);
  if (text === undefined) throw new Error(`The docs for agents link ${name}, which does not exist`);
  return text;
}

/** `llms.txt`: the index, its links to the pages under `site` in full, and one to `llms-full.txt`. */
export function llms(all: Map<string, string>, site: URL): string {
  const index = page(all, INDEX).replace(
    LINK,
    (_, name: string) => `](${new URL(`${AGENT_DOCS}/${name}`, site).toString()})`,
  );
  const full = new URL("llms-full.txt", site).toString();
  return `${index.trimEnd()}\n\n## Optional\n\n- [Everything in one file](${full})\n`;
}

/** `llms-full.txt`: the index, then each page it links, in its order. */
export function llmsFull(all: Map<string, string>): string {
  const linked = [...page(all, INDEX).matchAll(LINK)].map((match) => match[1] ?? "");
  const texts = [INDEX, ...new Set(linked)].map((name) => page(all, name).trimEnd());
  return `${texts.join("\n\n---\n\n")}\n`;
}

/** A file as a static response: Markdown or plain text (the Worker sets the type again on the site). */
export function fileResponse(name: string, text: string): Response {
  const type = name.endsWith(".md") ? "text/markdown" : "text/plain";
  return new Response(text, { headers: { "Content-Type": `${type}; charset=utf-8` } });
}
