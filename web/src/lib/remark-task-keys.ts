import { splitTaskKeys } from "@/lib/task-key";

// A remark plugin marking the task keys in markdown's text (`splitTaskKeys`) as `<span data-task-key>`, which
// `Markdown` renders as task links. Code, links and their kin keep their text as written.

interface Node {
  type: string;
  value?: string;
  children?: Node[];
  data?: { hName?: string; hProperties?: Record<string, string> };
}

/** Nodes whose text is never a task link: code is quoted as is, and a link is already one. */
const SKIP = new Set(["code", "inlineCode", "link", "linkReference", "definition", "html"]);

function marked(node: Node, repo: string | undefined): Node[] {
  return splitTaskKeys(node.value ?? "", repo).map((part) =>
    typeof part === "string"
      ? { type: "text", value: part }
      : {
          type: "text",
          value: part.text,
          data: { hName: "span", hProperties: { dataTaskKey: part.key } },
        },
  );
}

function visit(node: Node, repo: string | undefined): void {
  if (!node.children || SKIP.has(node.type)) return;
  node.children = node.children.flatMap((child) => {
    if (child.type === "text") return marked(child, repo);
    visit(child, repo);
    return [child];
  });
}

/** The plugin, `repo` being the project's task repository (for `owner/repo#12`), if known. */
export function remarkTaskKeys({ repo }: { repo?: string | undefined } = {}) {
  return (tree: Node) => {
    visit(tree, repo);
  };
}
