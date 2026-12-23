// The docs for agents of each fact version, as scripts/agent_docs.py wrote them in src/agents/<version>/ (never typed
// by hand; another version's folder is never rewritten, so a published version's URL keeps its pages). The newest
// version is also /docs/agents/, /llms.txt and /llms-full.txt (docs/spec/site.md, Docs).

const files = import.meta.glob<string>("../agents/*/*", {
  query: "?raw",
  import: "default",
  eager: true,
});

/** The pages bundled into `llms-full.txt`, in reading order. */
export const BUNDLED = ["index.md", "layout.md", "authoring.md", "sdk.md", "examples.md"];
export const FULL = "llms-full.txt";

/** Compare two `X.Y.Z` versions by number, so 0.27.10 comes after 0.27.9. */
export function compareVersions(a: string, b: string): number {
  const [x, y] = [a, b].map((v) => v.split(".").map(Number));
  for (let i = 0; i < 3; i++) {
    const d = (x?.[i] ?? 0) - (y?.[i] ?? 0);
    if (d !== 0) return d;
  }
  return 0;
}

function byVersion(): Map<string, Map<string, string>> {
  const versions = new Map<string, Map<string, string>>();
  for (const [path, text] of Object.entries(files)) {
    const [version, name] = path.split("/").slice(-2) as [string, string];
    const pages = versions.get(version) ?? new Map<string, string>();
    pages.set(name, text);
    versions.set(version, pages);
  }
  return versions;
}

const VERSIONS = byVersion();

/** Every version with docs, newest first. */
export function versions(): string[] {
  return [...VERSIONS.keys()].sort((a, b) => compareVersions(b, a));
}

/** The newest version's: what /docs/agents/ and /llms.txt serve. */
export function newest(): string {
  const [first] = versions();
  if (first === undefined)
    throw new Error("No docs for agents in src/agents/: run scripts/agent_docs.py");
  return first;
}

/** A version's files by name, `llms-full.txt` (its pages bundled) included. */
export function pages(version: string): Map<string, string> {
  const found = VERSIONS.get(version);
  if (found === undefined) throw new Error(`No docs for agents of fact ${version}`);
  const bundle = BUNDLED.map((name) => {
    const text = found.get(name);
    if (text === undefined) throw new Error(`The docs for agents of fact ${version} lack ${name}`);
    return text.trimEnd();
  });
  return new Map([...found, [FULL, `${bundle.join("\n\n---\n\n")}\n`]]);
}

/** A version's file as a static response: Markdown or plain text (the Worker sets the type again on the site). */
export function fileResponse(name: string, text: string): Response {
  const type = name.endsWith(".md") ? "text/markdown" : "text/plain";
  return new Response(text, { headers: { "Content-Type": `${type}; charset=utf-8` } });
}
